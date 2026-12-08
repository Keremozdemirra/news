"""The copy sweep of 8 Dec 2026 (owner: "Shorts" printed on an Instagram frame, then contrast frames, "each ... each", lists of
three, two sentences of one length, slogans and "Thanks —" in the copy the desk prints itself). Every case is a string that
went out or was about to: the checks that held them back are in aidaily/copy.py (COMMA_NOT, EACH_EACH, fixed_problems,
VOICE_RULES) and the fixed text of the desk is read against them here, so a new foot line or template cannot bring one back."""
import ast
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from aidaily import copy, corrections_push as cp, desk, distribution, platforms, site, spoken

ROOT = Path(__file__).resolve().parent.parent
AIDAILY = ROOT / "aidaily"


class StoryCopyGates(unittest.TestCase):
    def test_x_not_y_is_a_contrast_frame(self):
        for text in ("Archive photo, not from this event.", "Shares rose 5%, not 8%.", "He said it will pay, not appeal."):
            self.assertTrue(copy.COMMA_NOT.search(text), text)
            self.assertTrue([t for t in copy.tells(text) if t.startswith("contrast frame")], text)

    def test_a_clause_that_only_negates_is_left_alone(self):
        for text in ("The deal will close in 2027, not before.", "It will not be ready, not yet.", "Talks resumed, not all sides attended.",
                     'The minister said "this is a wave, not a ripple".'):
            self.assertEqual([t for t in copy.tells(text) if t.startswith("contrast frame")], [], text)

    def test_each_each_in_one_sentence_is_held(self):
        text = "Each side blames the other, and each says the talks failed."
        self.assertTrue([t for t in copy.tells(text) if t.startswith("each")])
        self.assertEqual([t for t in copy.tells("Each side blames the other. Each talks round ended early.") if t.startswith("each")], [])

    def test_a_closing_ask_that_names_three_things_is_not_used(self):
        story = {"title": "Cyberattacks disrupt manufacturing, finance and entertainment",
                 "summary": "Cyberattacks hit manufacturing, finance and entertainment firms."}
        self.assertIn("a list of three", copy.share_problems(story, "if you work in manufacturing, finance or entertainment"))
        self.assertNotIn("a list of three", copy.share_problems(story, "if you work in manufacturing or finance"))

    def test_the_reply_check_holds_a_slogan_style_reply(self):
        caption = "Nvidia investor sues board. The suit says the board hid facts. Written by AI from named newsrooms."
        for reply in ("Thanks for reading, the post covers the report, not the rumor.", "Thanks for reading \u2014 the sources are in the caption."):
            self.assertTrue(desk.check_reply(reply, caption), reply)
        self.assertEqual(desk.check_reply("Thanks for reading. The sources are in the caption.", caption), [])

    def test_the_spoken_gate_holds_a_comma_not_and_a_flat_run(self):
        facts = ["x"]
        pub = "Shares rose five percent on the day"
        a = spoken.gate("Shares rose five percent, not eight, on the day and nothing else moved much at all. " * 1, facts, pub)
        self.assertTrue([p for p in a if "contrast frame" in p], a)
        flat = "The company said profit rose in the third quarter. The bank said loans fell in the second quarter."
        self.assertTrue([p for p in spoken.gate(flat, facts, pub) if "side by side" in p])


class WriterPromptsCarryTheVoiceRules(unittest.TestCase):
    def test_every_prompt_that_writes_published_copy_says_it(self):
        main = copy.prompt("STORY BLOCK")
        self.assertIn("not X but Y", main)
        self.assertIn("each ... each", main)
        self.assertIn("same length", main)
        self.assertNotIn("{voice_rules}", main)
        for name in ("CARRY_PROMPT", "BRIEF_PROMPT"):
            text = getattr(copy, name).format(stories="S", voice_rules=copy.VOICE_RULES)
            self.assertIn("each ... each", text, name)
        self.assertIn("{voice_rules}", desk.REPLY_PROMPT)
        self.assertIn("each ... each", desk.REPLY_PROMPT.format(caption="c", comment="q", voice_rules=copy.VOICE_RULES))
        self.assertIn("X, not Y", spoken.PROMPT)
        self.assertIn("each ... each", spoken.PROMPT)

    def test_the_cover_claim_gate_holds_a_contrast(self):
        from aidaily import hooks
        pub = "Fed holds rates after the meeting and does not cut them"
        self.assertTrue([p for p in hooks.gate("Fed holds rates, not cuts them", "Fed", pub) if "contrast" in p])
        self.assertFalse([p for p in hooks.gate("Fed holds rates after the meeting", "Fed", pub) if "contrast" in p])
        self.assertIn("X, not Y", hooks.PROMPT)

    def test_the_share_for_field_asks_for_at_most_two_things(self):
        self.assertIn('never "A, B or C"', copy.PROMPT)


class FixedTextOfTheDesk(unittest.TestCase):
    """What the desk prints without any source behind it."""

    def clean(self, text, where):
        self.assertEqual(copy.fixed_problems(text), [], f"{where}: {text!r}")

    def test_the_fixed_strings(self):
        from aidaily import broll, entities, templates, storyfamily
        desk_json = json.loads((ROOT / "desk.json").read_text())
        rows = {"CTA_ARTICLE": templates.CTA_ARTICLE, "CTA_ARTICLES": templates.CTA_ARTICLES, "CTA_ANSWER": templates.CTA_ANSWER,
                "REPLY_LINE": platforms.REPLY_LINE, "REPLY_LINE_COMPANY": platforms.REPLY_LINE_COMPANY.format(name="Nvidia"),
                "correction template": cp.TEMPLATE.format(url="https://boardread.news/s/x/"),
                "archive photo": entities.archive_label("scene", ""), "archive sport": entities.archive_label("scene", "Sport"),
                "archive footage": broll.LABEL, "bluesky pin": distribution.short_pin_text(), "feed description": distribution.FEED_DESC,
                "source_line": desk_json["source_line"]}
        for i, t in enumerate(desk_json["source_replies"]):
            rows[f"source_replies[{i}]"] = t
        for k, t in desk_json["threads_questions"].items():
            rows[f"threads_questions.{k}"] = t
        for k, t in site.FOLLOW_WHY.items():
            rows[f"FOLLOW_WHY.{k}"] = t
        for slug, title, line, _live in __import__("aidaily.play", fromlist=["GAMES"]).GAMES:
            rows[f"game line {slug}"] = line
        self.assertNotIn("send_prompts", desk_json)  # the generic "Send this to a colleague who ..." asks are gone
        self.assertNotIn("send_line", desk_json)
        for where, text in rows.items():
            self.clean(text, where)

    def test_no_dash_in_a_string_the_desk_prints(self):
        # the dash a writer reply is cleaned of (copy.DASHES) is the only one allowed: its table and the regexes that find a dash
        for path in sorted(AIDAILY.rglob("*.py")):
            tree = ast.parse(path.read_text())
            docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
                    and n.body and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and len(n.value) > 8 and re.search("[\u2014\u2013]", n.value):
                    ok = path.name in ("copy.py", "desk.py", "drift.py", "captionlint.py", "spoken.py", "corrections_push.py", "enrich.py")
                    self.assertTrue(ok or re.search(r"\\d|\(\?|\[", n.value), f"{path.name}:{n.lineno}: a dash in {n.value[:60]!r}")

    def test_platform_words_on_instagram_frames(self):
        """On Instagram it is Reels and Stories; "Short" is YouTube's word (owner, 8 Dec 2026: "Shorts" on an Instagram frame)."""
        instagram = ("templates", "storyfamily", "feedlayouts", "cards", "reelcard", "cardvideo", "reel", "instagram", "covers",
                     "storycover", "datacard")
        for name in instagram:
            tree = ast.parse((AIDAILY / f"{name}.py").read_text())
            docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
                    and n.body and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
                    self.assertFalse(re.search(r"\bShorts?\b", n.value), f"{name}.py:{n.lineno}: {n.value[:70]!r}")

    def test_the_story_frames_that_ask_something(self):
        from aidaily import storyfamily
        html = storyfamily.story_follow("@boardread", "Business and world news", "1 Dec")
        text = re.sub(r"<[^>]+>", " ", html)
        self.assertNotIn("every day", text)
        self.assertNotIn("moves business", text)
        self.assertNotIn("moves business", site.TAGLINE)
        self.assertIn("Tap the name above to follow", text)
        self.assertIn("Updated daily", re.sub(r"<[^>]+>", " ", storyfamily.story_games([("Topfloor", "No. 1"), ("Tickerflip", "No. 2")], "1 Dec", "boardread.news/play")))

    def test_pages_the_site_prints_by_itself(self):
        pages = {"about": site.about_page(), "standards": site.standards_page(), "contact": site.contact_page()}
        with mock.patch.object(site, "stats", return_value={}), mock.patch.object(site, "tg_invite", lambda *_a, **_k: "https://t.me/x"):
            pages["follow"] = site.follow_page()
        for name, html in pages.items():
            for block in re.split(r"</?(?:p|li|h\d|div|dd|dt|summary)[^>]*>", html):
                text = re.sub(r"<[^>]+>", "", block).strip()
                found = [f for f in copy.fixed_problems(text) if not f.startswith(("three in a row", "two sentences"))]
                self.assertEqual(found, [], f"{name}: {text[:80]!r}")

    def test_the_standards_page_says_what_the_article_says(self):
        """The page quoted a line no article carries ("Written by AI from the sources listed"): the claim and the line agree."""
        page = re.sub(r"<[^>]+>", " ", site.standards_page())
        self.assertNotIn("Written by AI from the sources listed", page)
        self.assertIn("written by an AI model", page)
        process = site.process_line({"id": "x", "sources": ["Reuters", "Bloomberg"], "urls": [], "links": []}) if hasattr(site, "process_line") else ""
        if process:
            self.assertIn("Written by an AI model", process)
            self.assertNotIn("not a person", process)


class PersonIntroducedOnce(unittest.TestCase):
    """2026-12-07-1719-3: the dek and the report both opened with the full name and role."""
    C = {"person": "Pablo Hern\u00e1ndez de Cos",
         "dek": "Pablo Hern\u00e1ndez de Cos, due to lead the European Central Bank early next year, says he will act on inflation.",
         "linkedin_post": "Pablo Hern\u00e1ndez de Cos, the incoming president, says debt must not weaken the bank. He says it would act.\n\nSource: CNBC"}

    def test_the_check_names_the_repeat_and_the_repair_shortens_it(self):
        c = dict(self.C)
        self.assertEqual(copy.repeated_name(c), "Pablo Hern\u00e1ndez de Cos")
        copy.shorten_repeated_name(c)
        self.assertTrue(c["linkedin_post"].startswith("Hern\u00e1ndez de Cos, the incoming president"))
        self.assertEqual(copy.repeated_name(c), "")
        self.assertIn("Source: CNBC", c["linkedin_post"])

    def test_a_report_with_no_dek_name_keeps_the_full_name(self):
        c = dict(self.C, dek="The bank will act on inflation, its next president says.")
        self.assertEqual(copy.repeated_name(c), "")
        self.assertEqual(copy.shorten_repeated_name(c), "")

    def test_the_prompt_says_so(self):
        self.assertIn("never the full name and role again", copy.PROMPT)


class CorrectionLine(unittest.TestCase):
    def test_the_template_has_no_thanks_and_no_dash(self):
        self.assertNotIn("\u2014", cp.TEMPLATE)
        self.assertNotIn("Thanks", cp.TEMPLATE)

    def test_a_draft_saved_with_the_old_line_is_still_released_and_goes_out_as_the_new_one(self):
        post = {"id": "2026-12-01-2011-1"}
        old = cp.LEGACY_TEMPLATES[0].format(url=platforms.story_page(post))
        self.assertTrue(cp.is_template(post, {"telegram": old, "bluesky": cp.reply_text(post)}))
        self.assertFalse(cp.is_template(post, {"telegram": old + " Thanks again."}))


if __name__ == "__main__":
    unittest.main()
