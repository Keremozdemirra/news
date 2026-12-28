"""Every sentence of the public Standards page that states a rule has a test that fails when the desk stops keeping it
(scorecard 9e, audit 2026-12-02). The page is the promise; this file is the map from each sentence to the tests that hold it.

A sentence the page gains or changes is not in the map, and test_every_sentence_is_mapped fails until someone maps it: to the
tests that enforce it, or to NOT_A_RULE (a heading, a disclaimer), or to UNENFORCED with the reason no code can keep it. The
last one is the owner's to read: the page promises something no test, and perhaps no code, can check."""
import importlib
import re
import unittest

from aidaily import copy, outlets, site

# the tests that hold each sentence: "module.Class.test_name" (resolved below, so a renamed or deleted test fails here)
ENFORCED = {
    "Every article lists its newsrooms and links to each original.": [
        "test_site.SitePages.test_story_page_has_sources_share_links_related_and_neighbours",
        "test_standards_enforced.Standards.test_each_named_newsroom_has_its_own_link",
        "test_accuracy.Sources.test_apply_drops_them_before_the_post_is_built"],
    "An AI model writes it from the source text.": [
        "test_standards_enforced.Standards.test_the_model_that_wrote_a_story_is_kept_on_it"],
    "Code checks it before publishing: every number must appear in the source, and commentary is rejected.": [
        "test_copy.Copy.test_invented_number_falls_back_to_source", "test_copy.Grounding.test_commentary_closers_are_caught",
        "test_desk.Replies.test_rejects_commentary"],
    "Each article says it was written by an AI model.": [
        "test_site.SiteMeta.test_story_page_structured_data_and_footer",
        "test_desk.Hashtags.test_caption_order_body_sources_send_tags_then_ai_note"],
    "Images are licensed and credited under the picture.": ["test_photo_meta.PhotoMeta.test_a_photo_without_meta_fails",
                                                            "test_photo_meta.PhotoMeta.test_a_licence_outside_the_list_fails"],
    "A photo shows the topic.": ["test_photo_relevance.Rejected.test_each_live_case_is_a_reject",
                                 "test_photo_relevance.Accepted.test_matching_photos_pass"],
    "A company logo is used only from a public-domain source or the company's own press kit, with the source kept on record, "
    "and never on a story about a lawsuit, a death, fraud or layoffs.": [
        "test_photo_meta.Logos.test_a_logo_with_no_source_fails", "test_photo_meta.Logos.test_a_press_kit_source_passes",
        "test_photo_meta.Logos.test_public_domain_with_a_cc_by_licence_fails", "test_photo_meta.Logos.test_critical_stories_take_no_logo"],
    "Times are UTC.": ["test_review_site.Times.test_a_time_carries_its_date_unless_it_is_today"],
    "A war, disaster, accident or political event is reported when four or more newsrooms carry it.": [
        "test_public_events.Events.test_public_events_get_through_with_four_newsrooms"],
    "That second exception never covers suicide, sexual or domestic violence, a crime against a private person or its trial, "
    "or a child as the victim of a crime.": ["test_public_events.Events.test_what_stays_out"],
    "The desk skips violence, abuse and death.": [
        "test_obituary.SkipTopic.test_violence_accidents_and_unnamed_deaths_stay_skipped",
        "test_accuracy.Buffett.test_the_same_words_about_an_unnamed_or_thinly_carried_death_stay_skipped"],
    "The death of a public figure is reported as news.": [
        "test_obituary.SkipTopic.test_a_named_persons_natural_death_is_not_skipped",
        "test_accuracy.Buffett.test_pick_keeps_a_death_the_nine_newsrooms_carry",
        "test_accuracy.Event.test_the_buffett_tributes_must_say_he_died"],
}
NOT_A_RULE = {
    "Sources are named and linked.": "heading of the next sentence",
    "AI writes each article.": "heading of the next three sentences",
    "No original reporting.": "heading of the next sentence",
    "Photos are credited.": "heading of the next three sentences",
    "Logos are their owners' marks.": "heading of the next two sentences",
    "Topics we skip.": "heading of the next two sentences",
    "BoardRead is not affiliated with, endorsed by or sponsored by any company whose name or logo appears here.":
        "a disclaimer about the world, not a promise about the desk",
}
# no code can keep these: the page promises something the desk has no way to check. For the owner's wording review.
UNENFORCED = {
    "BoardRead summarises named reporting and has no anonymous sources of its own.":
        "true by construction (the desk has no reporter), but no test can show a source is not anonymous",
    "A photo may not show the event.": "what a photo shows of an event is a judgment; photofit and the scene gate test the topic, not the absence of the event",
}


def sentences_of_the_page():
    html = site.standards_page()
    block = html[html.index("<h2>Standards</h2>"):html.index("<h2>Corrections</h2>")]
    out = []
    for li in re.findall(r"<li>(.*?)</li>", block, re.S):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", li)).replace("&amp;", "&").replace("&quot;", '"').strip()
        out += [x.strip() for x in re.split(r"(?<=[.])\s+(?=[A-Z\"])", text) if x.strip()]
    return out


def resolve(test_id):
    mod, cls, name = test_id.split(".")
    return getattr(getattr(importlib.import_module(mod), cls), name)


class Standards(unittest.TestCase):
    def test_every_sentence_is_mapped(self):
        known = set(ENFORCED) | set(NOT_A_RULE) | set(UNENFORCED)
        page = sentences_of_the_page()
        self.assertEqual([s for s in page if s not in known], [], "a Standards sentence has no enforcing test: map it")
        self.assertEqual([s for s in known if s not in page], [], "the map holds a sentence the page no longer says")

    def test_every_mapped_test_exists(self):
        for sentence, ids in ENFORCED.items():
            self.assertTrue(ids, sentence)
            for test_id in ids:
                self.assertTrue(callable(resolve(test_id)), f"{sentence!r}: {test_id}")

    def test_the_map_never_claims_a_sentence_is_both_enforced_and_not(self):
        self.assertEqual(set(ENFORCED) & set(UNENFORCED), set())
        self.assertEqual(set(ENFORCED) & set(NOT_A_RULE), set())

    def test_each_named_newsroom_has_its_own_link(self):
        post = {"sources": ["CNBC", "Reuters", "The Guardian"],
                "source_urls": ["https://www.cnbc.com/2026/12/01/a.html", "https://www.reuters.com/world/b/", "https://www.theguardian.com/world/c"]}
        self.assertEqual({o for o, _ in outlets.source_mix(post)}, {"CNBC", "Reuters", "The Guardian"})
        self.assertEqual(len({u for _, u in outlets.source_mix(post)}), 3)

    def test_the_model_that_wrote_a_story_is_kept_on_it(self):
        s = {"title": "Euronews on Davos", "summary": "The board named a new chief after a long search.", "source": "Euronews",
             "reports": [], "lane": "news"}
        row = {"id": 0, "relevant": True, "fits_category": True, "topic": "Business", "company": "", "backer": "", "person": "",
               "person_role": "", "orgs": [], "figure": "", "image_query": "", "venue": "", "company_domain": "", "_model": "claude-sonnet-5-5",
               "headline": "Board names a new chief after a long search", "dek": "The board named a new chief.", "x_post": "x",
               "linkedin_post": "The search was long.\n\nSource: Euronews"}
        copy.apply([s], [row])
        self.assertEqual(s["copy_model"], "claude-sonnet-5-5")


if __name__ == "__main__":
    unittest.main()
