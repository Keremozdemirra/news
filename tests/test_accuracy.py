"""The copy gates of the 2026-12-02 audit (work package WP3), each built from the real case that found it: a cause stated more
firmly than its source (FAA), a poll scenario as the result (Lisnard), an event the sources lead with and the headline omits
(Buffett), a source that is not about the story (two Verge deal pages), a sentence cut in two (three bodies), a filing that is a
quarter old (three Nvidia posts) and a count of our own reports that is not the count (the Lutnick post).

Source sentences below are the audit's evidence quoted into fixtures (findings CA-01, CA-03, G1), not fetched pages."""
import unittest
from datetime import datetime, timezone
from unittest import mock

from aidaily import accuracy as A
from aidaily import contribution as K
from aidaily import copy, desk, postcheck

from test_desk import Tmp, story as desk_story

FAA = {"title": "FAA chief blames bad router installation for nationwide ground stop", "source": "CNBC",
       "summary": "Bryan Bedford told a Senate panel the ground stop followed a new router installed at a remote site in Arkansas. "
                  "He described a bad installation and a faulty fiber optic cable as suspected root causes. "
                  "The outage delayed or canceled thousands of flights.",
       "reports": [{"outlet": "The Guardian", "title": "Flights grounded across US after FAA router failure",
                    "summary": "L3Harris said an incompatibility between two router types overwhelmed the network."}]}
FAA_COPY = {"headline": "FAA chief says bad router installation caused Nov. 13 nationwide ground stop",
            "dek": "L3Harris Technologies, which maintains the system, said Monday that an incompatibility between two router types "
                   "overwhelmed the network.",
            "linkedin_post": "Bryan Bedford, the FAA administrator, told Congress a new router was installed badly at a remote site in "
                             "El Dorado, Arkansas. The rare ground stop delayed or canceled thousands of US flights.\n\nSource: CNBC"}

LISNARD = {"title": "Surging right-wing Lisnard leapfrogs far-left's Melenchon in new French presidential poll", "source": "Politico Europe",
           "summary": "An Ifop Fiducial poll showed Lisnard qualifying for the runoff 22% to 20% only if all his centrists and "
                      "conservative competitors dropped out. The survey was conducted Nov. 25-27.", "reports": []}
LISNARD_COPY = {"headline": "Cannes mayor Lisnard passes Melenchon in new French presidential poll",
                "dek": "The right-wing mayor of Cannes ranks ahead of the far-left leader in the latest poll for the presidential election.",
                "linkedin_post": ""}

BUFFETT = {"title": "Warren Buffett dies at 96", "source": "Fortune",
           "summary": "Buffett, who died Dec. 1 at 96, led Berkshire Hathaway for six decades.",
           "reports": [{"outlet": "Mint", "title": "A man of extraordinary wisdom: leaders pay tribute to Warren Buffett",
                        "summary": "Warren Buffett died Tuesday at 96."},
                       {"outlet": "The New York Times", "title": "Business leaders remember Buffett", "summary": "Tributes poured in."}]}
BUFFETT_COPY = {"headline": "Business leaders pay tribute to Warren Buffett",
                "dek": "Bill Gates, Tim Cook, Jamie Dimon and Melinda French Gates remember his investment wisdom, generosity and humility.",
                "linkedin_post": ""}


class Cause(unittest.TestCase):
    def test_a_cause_the_source_calls_suspected_is_held(self):
        got = A.cause_problems(FAA, FAA_COPY)
        self.assertEqual(len(got), 1)
        self.assertIn("suspected root causes", got[0])
        self.assertIn(got[0], A.writer_problems(FAA, FAA_COPY))

    def test_verify_holds_it_and_the_hedged_headline_passes(self):
        self.assertTrue(any("states a cause" in p for p in copy.verify(FAA, FAA_COPY)))
        ok = dict(FAA_COPY, headline="FAA chief says bad router installation and faulty fiber line are suspected causes of ground stop")
        self.assertEqual([p for p in copy.verify(FAA, ok) if "cause" in p], [])

    def test_a_cause_a_source_states_as_fact_passes(self):
        story = {"title": "Ford ends car production in Cologne", "source": "Reuters",
                 "summary": "The end of car production in Cologne leads to the loss of 2,300 jobs, the company said.", "reports": []}
        c = {"headline": "Ford's end of car production in Cologne leads to 2,300 job losses", "dek": "", "linkedin_post": ""}
        self.assertEqual(A.cause_problems(story, c), [])

    def test_a_cause_with_no_source_sentence_is_held(self):
        story = {"title": "Shares fall", "source": "Reuters", "summary": "Shares fell 3% on Monday as investors waited for the Fed.", "reports": []}
        c = {"headline": "Shares fall 3% because the Fed will cut rates", "dek": "", "linkedin_post": ""}
        self.assertTrue(A.cause_problems(story, c))

    def test_a_schedule_is_not_a_cause(self):
        # "is due to testify" (2026-11-30-0007-1) and "for cause" (2026-12-02-0604-1) are not claims of cause
        story = {"title": "Nvidia CEO due to testify", "source": "Reuters", "summary": "Jensen Huang is due to testify before Congress this week.", "reports": []}
        c = {"headline": "Nvidia CEO Jensen Huang is due to testify before Congress this week", "dek": "", "linkedin_post": ""}
        self.assertEqual(A.cause_problems(story, c), [])
        self.assertFalse(A.CAUSE_VERB.search("Colorado State fires coach Jim Mora for cause over staff conduct"))

    def test_a_hedge_the_copy_drops_is_held_and_one_it_keeps_passes(self):
        story = {"title": "Spain's Vox", "source": "Reuters",
                 "summary": "A far-right party could enter government in Spain after the vote, polls suggest.", "reports": []}
        held = {"headline": "Far-right party enters government in Spain after the vote", "dek": "", "linkedin_post": ""}
        kept = {"headline": "Far-right party could enter government in Spain after the vote", "dek": "", "linkedin_post": ""}
        self.assertTrue(any("drops the source's hedge" in p for p in A.cause_problems(story, held)))
        self.assertEqual(A.cause_problems(story, kept), [])

    def test_a_plan_written_as_a_done_deed_is_held(self):
        # 2026-12-01-1511-1: the sources said Wilcox "is set to leave"; the headline said he leaves
        story = {"title": "Football director news at the club", "source": "ESPN", "reports": [],
                 "summary": "Sources told ESPN that Jason Wilcox is set to leave Manchester United after two and a half years."}
        done = {"headline": "Jason Wilcox leaves Manchester United after two and a half years", "dek": "", "linkedin_post": ""}
        plan = dict(done, headline="Jason Wilcox is set to leave Manchester United after two and a half years")
        self.assertTrue(any("drops the source's hedge" in p for p in A.cause_problems(story, done)))
        self.assertEqual(A.cause_problems(story, plan), [])

    def test_the_month_may_and_could_not_are_no_hedge(self):
        self.assertFalse(A._hedged("The company said on May 5 that it will cut 400 jobs."))
        self.assertFalse(A._hedged("The company could not be reached for comment."))
        self.assertTrue(A._hedged("The cut may reach 400 jobs."))

    def test_no_sources_means_nothing_to_compare(self):
        self.assertEqual(A.cause_problems({"title": "", "summary": "", "reports": []}, FAA_COPY), [])


class HedgeClause(unittest.TestCase):
    """The hedge-drop rule judges the clause a headline restates, not the whole source sentence (reviewer, 2026-12-02)."""

    def test_a_headline_that_restates_the_unhedged_clause_drops_nothing(self):
        story = {"title": "Fed holds rates, says inflation may ease", "source": "Reuters", "summary": "", "reports": []}
        self.assertEqual(A.cause_problems(story, {"headline": "Fed holds rates", "dek": "", "linkedin_post": ""}), [])
        self.assertEqual(A.cause_problems(story, {"headline": "Fed holds interest rates steady", "dek": "", "linkedin_post": ""}), [])

    def test_a_headline_that_states_the_hedged_clause_as_fact_is_held(self):
        story = {"title": "Fed holds rates, says inflation may ease", "source": "Reuters", "summary": "", "reports": []}
        plan = {"title": "Feijoo is set to lead a new government in Spain after the vote", "source": "El Pais", "summary": "", "reports": []}
        self.assertTrue(A.cause_problems(plan, {"headline": "Feijoo leads new government in Spain", "dek": "", "linkedin_post": ""}))
        self.assertEqual(A.cause_problems(plan, {"headline": "Feijoo set to lead new government in Spain", "dek": "", "linkedin_post": ""}), [])

    def test_a_hedge_about_another_matter_does_not_soften_a_stated_cause(self):
        story = {"title": "Router failure caused the ground stop, but more tests may follow", "source": "CNBC", "summary": "", "reports": []}
        self.assertEqual(A.cause_problems(story, {"headline": "Router failure caused the ground stop", "dek": "", "linkedin_post": ""}), [])

    def test_every_golden_story_passes_with_its_own_title_and_first_sentence(self):
        import json
        from pathlib import Path
        held = []
        for f in sorted((Path(__file__).parent / "fixtures" / "golden").glob("*.json")):
            d = json.loads(f.read_text())
            story = d.get("story", d)
            title, summ = story.get("title", ""), story.get("summary", "")
            if not title:
                continue
            copy_ = {"headline": title, "dek": (A._sentences(summ) or [""])[0], "linkedin_post": ""}
            got = A.cause_problems(story, copy_)
            if got:
                held.append((f.name, got[0][:100]))
        self.assertEqual(held, [])


class Poll(unittest.TestCase):
    def test_a_scenario_result_without_scenario_pollster_or_dates_is_held(self):
        got = A.poll_problems(LISNARD, LISNARD_COPY)
        self.assertEqual(len(got), 3, got)
        self.assertTrue(any("pollster" in g and "Ifop" in g for g in got))
        self.assertTrue(any("scenario" in g for g in got))
        self.assertTrue(any("field dates" in g for g in got))

    def test_a_dek_with_pollster_scenario_and_dates_passes(self):
        ok = dict(LISNARD_COPY, headline="Lisnard edges Melenchon 22% to 20% in an Ifop scenario where rivals step aside",
                  dek="An Ifop Fiducial poll fielded Nov. 25-27 models a runoff in which centrist and conservative candidates drop out.")
        self.assertEqual(A.poll_problems(LISNARD, ok), [])

    def test_a_story_that_is_not_about_a_poll_is_left_alone(self):
        self.assertEqual(A.poll_problems(LISNARD, {"headline": "Lisnard visits Cannes", "dek": "", "linkedin_post": ""}), [])

    def test_a_source_without_dates_does_not_demand_them(self):
        story = dict(LISNARD, summary="An Ifop poll showed Lisnard ahead of Melenchon if centrists dropped out.")
        c = {"headline": "Lisnard leads Melenchon in an Ifop poll if centrists drop out", "dek": "", "linkedin_post": ""}
        self.assertEqual(A.poll_problems(story, c), [])


class Event(unittest.TestCase):
    def test_the_buffett_tributes_must_say_he_died(self):
        got = A.event_problems(BUFFETT, BUFFETT_COPY)
        self.assertEqual(got, ["the sources lead with a death the headline and dek never state"])
        self.assertIn(got[0], copy.verify(BUFFETT, BUFFETT_COPY))

    def test_a_headline_or_dek_that_says_it_passes(self):
        for c in (dict(BUFFETT_COPY, headline="Warren Buffett dies at 96; business leaders pay tribute"),
                  dict(BUFFETT_COPY, dek="Warren Buffett died Dec. 1 at 96; Bill Gates and Tim Cook remember his generosity.")):
            self.assertEqual(A.event_problems(BUFFETT, c), [])

    def test_an_arrest_and_a_resignation_are_events_too(self):
        arrest = {"title": "Police arrest former minister over fraud", "source": "AFP", "summary": "", "reports": [
            {"outlet": "BBC", "title": "Ex-minister arrested", "summary": ""}]}
        self.assertTrue(A.event_problems(arrest, {"headline": "Former minister faces fraud inquiry", "dek": "", "linkedin_post": ""}))
        self.assertEqual(A.event_problems(arrest, {"headline": "Police arrest former minister over fraud", "dek": "", "linkedin_post": ""}), [])
        quit_ = {"title": "Danantara investment chief Pandu Sjahrir resigns", "source": "SCMP", "summary": "", "reports": []}
        self.assertEqual(A.event_problems(quit_, {"headline": "Danantara investment chief Pandu Sjahrir resigns", "dek": "", "linkedin_post": ""}), [])
        self.assertTrue(A.event_problems(quit_, {"headline": "Danantara reviews its portfolio", "dek": "", "linkedin_post": ""}))

    def test_a_word_in_one_report_of_many_is_not_the_lead_fact(self):
        story = {"title": "Tesla and SpaceX merger", "source": "WSJ", "summary": "An all-stock deal.", "reports": [
            {"outlet": "A", "title": "Tesla to merge with SpaceX", "summary": "The founder was arrested in 2010."},
            {"outlet": "B", "title": "Musk confirms merger", "summary": "Shares rose."},
            {"outlet": "C", "title": "Merger details", "summary": "Terms were not disclosed."}]}
        self.assertEqual(A.event_problems(story, {"headline": "Tesla and SpaceX agree an all-stock merger", "dek": "", "linkedin_post": ""}), [])

    def test_a_court_dismissal_and_a_layoff_are_no_departure(self):
        # reviewer cases 2026-12-02: routine news with many honest phrasings must not be held for a "resignation"
        court = {"title": "Judge dismisses Trump suit against New York Times", "source": "Reuters", "summary": "", "reports": [
            {"outlet": "AP", "title": "Federal judge dismissed Trump's lawsuit", "summary": ""},
            {"outlet": "CNN", "title": "Trump's $15 billion suit dismissed", "summary": ""}]}
        self.assertEqual(A.lead_events(court), [])
        self.assertEqual(A.event_problems(court, {"headline": "Federal judge throws out Trump's $15 billion lawsuit against Times",
                                                  "dek": "", "linkedin_post": ""}), [])
        layoff = {"title": "Tesla fires 5% of staff as sales slump", "source": "Reuters", "summary": "", "reports": []}
        self.assertEqual(A.event_problems(layoff, {"headline": "Tesla cuts 5% of workforce as sales slump", "dek": "", "linkedin_post": ""}), [])

    def test_a_person_fired_from_an_office_is_an_event_and_any_synonym_states_it(self):
        fired = {"title": "Board fires Acme chief executive Jane Doe", "source": "Reuters", "summary": "", "reports": []}
        self.assertEqual(A.lead_events(fired), ["resignation"])
        for head in ("Acme ousts chief executive Jane Doe", "Acme replaces CEO Jane Doe", "Jane Doe out as Acme chief"):
            self.assertEqual(A.event_problems(fired, {"headline": head, "dek": "", "linkedin_post": ""}), [], head)
        self.assertTrue(A.event_problems(fired, {"headline": "Acme reports quarterly results", "dek": "", "linkedin_post": ""}))

    def test_a_tribute_headline_with_no_event_anywhere_is_held(self):
        story = {"title": "Leaders honour a retired chairman", "source": "AP", "summary": "", "reports": []}
        c = {"headline": "Business leaders pay tribute to a retired chairman", "dek": "", "linkedin_post": ""}
        self.assertTrue(any("never says what happened" in p for p in A.event_problems(story, c)))


class Sources(unittest.TestCase):
    THANKSGIVING = {"title": "Stocks just had their best Thanksgiving week since 2008. Back then, the S&P 500 plunged on Cyber Monday",
                    "summary": "The S&P 500 rose 3.4% in the holiday-shortened week.", "source": "MarketWatch",
                    "newsrooms": ["MarketWatch", "The Verge"], "outlets": ["MarketWatch", "The Verge"],
                    "timeline": [["MarketWatch", "2026-11-30T11:00:00+00:00"], ["The Verge", "2026-11-30T11:05:00+00:00"]],
                    "links": ["https://www.marketwatch.com/story/stocks-just-had-their-best-thanksgiving-week-since-2008",
                              "https://www.theverge.com/gadgets/1045423/best-early-cyber-monday-2026-deals-tech-gadgets-gift-ideas",
                              "https://www.theverge.com/gadgets/1046057/best-cyber-monday-deals-2026-tech-gadgets-gift-ideas"],
                    "reports": [{"outlet": "The Verge", "title": "The best early Cyber Monday 2026 deals on tech and gadgets",
                                 "summary": "Our Thanksgiving week picks: gift ideas and deals on laptops.",
                                 "url": "https://www.theverge.com/gadgets/1045423/best-early-cyber-monday-2026-deals-tech-gadgets-gift-ideas"},
                                {"outlet": "Reuters", "title": "Wall Street ends its best Thanksgiving week since 2008",
                                 "summary": "Stocks rallied as the S&P 500 gained 3.4%.", "url": "https://www.reuters.com/x"}]}
    HEAD = "Stocks finish their strongest Thanksgiving week since 2008"

    def test_the_deal_roundups_are_uncredited_and_the_newsroom_that_reported_it_stays(self):
        s = dict(self.THANKSGIVING)
        self.assertEqual(A.drop_unrelated_sources(s, self.HEAD, "The S&P 500 plunged on Cyber Monday in 2008."), ["The Verge"])
        self.assertEqual(s["newsrooms"], ["MarketWatch"])
        self.assertEqual(s["links"], ["https://www.marketwatch.com/story/stocks-just-had-their-best-thanksgiving-week-since-2008"])
        self.assertEqual([r["outlet"] for r in s["reports"]], ["Reuters"])
        self.assertEqual(s["timeline"], [["MarketWatch", "2026-11-30T11:00:00+00:00"]])

    def test_a_paraphrasing_newsroom_stays(self):
        story = {"title": "Spain heads to a snap election on Sunday", "summary": "", "source": "Reuters", "newsrooms": ["Reuters", "AP"],
                 "reports": [{"outlet": "AP", "title": "Spanish voters pick a new parliament",
                              "summary": "Housing costs and immigration dominate the campaign, voters told reporters.", "url": "https://ap/x"}]}
        self.assertEqual(A.drop_unrelated_sources(story, "Spain heads to a snap election on Sunday", "Polls open at 9am."), [])

    def test_apply_drops_them_before_the_post_is_built(self):
        s = dict(self.THANKSGIVING, lane="news")
        rows = [{"id": 0, "relevant": True, "fits_category": True, "topic": "Markets", "company": "", "backer": "", "person": "",
                 "person_role": "", "orgs": [], "figure": "", "image_query": "", "venue": "", "company_domain": "",
                 "headline": self.HEAD, "dek": "The S&P 500 rose 3.4% in the holiday-shortened week.", "x_post": "x",
                 "linkedin_post": "Reuters says stocks rallied as the S&P 500 gained 3.4%. Our report.\n\nSource: MarketWatch"}]
        copy.apply([s], rows)
        self.assertEqual(s["copy_status"], "ok")
        self.assertNotIn("The Verge", s["newsrooms"])
        self.assertEqual(s["dropped_sources"], ["The Verge"])

    def test_dropping_twice_changes_nothing_and_a_story_without_reports_has_nothing_to_drop(self):
        s = dict(self.THANKSGIVING)
        A.drop_unrelated_sources(s, self.HEAD, "")
        again = {k: (list(v) if isinstance(v, list) else v) for k, v in s.items()}
        self.assertEqual(A.drop_unrelated_sources(s, self.HEAD, ""), [])
        self.assertEqual(s["newsrooms"], again["newsrooms"])
        self.assertEqual(A.drop_unrelated_sources({"title": "x", "summary": "", "source": "A"}, "Any headline here", ""), [])

    def test_accents_and_a_surname_alone_still_meet(self):
        story = {"title": "Cannes mayor Lisnard passes Mélenchon in poll", "summary": "", "source": "Politico Europe", "newsrooms": ["Politico Europe", "FT"],
                 "reports": [{"outlet": "FT", "title": "Melenchon's alliance with the Greens", "summary": "La France Insoumise struck a deal.",
                              "url": "https://ft/x"}]}
        self.assertEqual(A.drop_unrelated_sources(story, "Cannes mayor Lisnard passes Mélenchon in new French presidential poll", ""), [])

    BUFFETT_LINKS = ["https://fortune.com/2026/12/01/warren-buffett-death-ceo-reactions-bill-gates-tim-cook-satya-nadella/",
                     "https://www.nytimes.com/2026/12/01/business/warren-buffett-death-reaction.html",
                     "https://www.wsj.com/politics/jensen-huang-tells-lawmakers-his-affair-didnt-compromise-national-security-39444170?mod=pls"]

    def test_a_stored_post_with_a_page_about_someone_else_is_flagged(self):
        post = {"headlines": ["Warren Buffett dies at 96; business leaders pay tribute"], "dek": "Bill Gates and Tim Cook remember him.",
                "body": "", "links": self.BUFFETT_LINKS, "source_urls": self.BUFFETT_LINKS[:2]}
        got = A.source_problems(post)
        self.assertEqual(len(got), 1)
        self.assertIn("jensen-huang", got[0])

    def test_the_audit_does_not_hold_one_paraphrased_page_but_the_pair_of_roundups(self):
        # reviewer cases 2026-12-02: on-topic pages whose address shares no word with the headline
        for head, url in (("Nasdaq edges higher at the open as chip and crypto stocks lead",
                           "https://www.wsj.com/finance/stocks/stock-futures-hold-on-to-gains-as-nvidia-ceo-readies-for-congress-5b1f"),
                          ("Anthropic ships ML-KEM post-quantum encryption in Claude",
                           "https://www.marketwatch.com/story/has-ai-cracked-digital-encryption-heres-what-it-means-for-bitcoin")):
            post = {"headlines": [head], "dek": "", "body": "", "source_urls": [url]}
            self.assertEqual(A.post_problems(post), [], head)
        pair = {"headlines": [self.HEAD], "dek": "", "body": "", "source_urls": self.THANKSGIVING["links"]}
        self.assertEqual(len(A.post_problems(pair)), 2)

    def test_a_stored_post_credits_the_verge_roundups_is_flagged_and_an_opaque_address_is_not(self):
        post = {"headlines": [self.HEAD], "dek": "The S&P 500 plunged on Cyber Monday in 2008, the last time stocks had a Thanksgiving week this strong.",
                "body": "", "source_urls": self.THANKSGIVING["links"] + ["https://www.ft.com/content/ad1c11e7-11c2-4f8b-a738-16e5da53d1c5?syn-25a6b1a6=1"]}
        got = A.source_problems(post)
        self.assertEqual(len(got), 2)
        self.assertTrue(all("theverge.com" in g for g in got))


class Fragments(unittest.TestCase):
    CASES = [("Aboud. the attacks targeted Palestinian villages.", "2026-12-01-1111-2"),
             ("Davos meeting. the appointment ends a period of leadership uncertainty.", "2026-12-01-1359-2"),
             ("AI slop. the cancellation disrupts indie developers' plans and leaves them scrambling.", "2026-12-01-1216-2")]

    def test_the_three_published_bodies_are_held(self):
        for body, pid in self.CASES:
            self.assertTrue(A.fragment_problems({"dek": "A dek.", "body": body}), pid)
            self.assertTrue(postcheck.reasons({"headlines": ["Head"], "dek": "A dek.", "body": body}), pid)

    def test_apply_mends_a_lowercase_start_it_can(self):
        s = {"title": "Euronews on Davos", "summary": "The board named a new chief after a long search at the Davos meeting.",
             "source": "Euronews", "reports": [], "lane": "news"}
        row = {"id": 0, "relevant": True, "fits_category": True, "topic": "Business", "company": "", "backer": "", "person": "",
               "person_role": "", "orgs": [], "figure": "", "image_query": "", "venue": "", "company_domain": "",
               "headline": "Board names a new chief after a long search", "dek": "The board named a new chief at the Davos meeting.",
               "x_post": "x", "linkedin_post": "The search lasted a long time. the appointment ends a period of leadership uncertainty at the board.\n\nSource: Euronews"}
        copy.apply([s], [row])
        self.assertNotIn(". the ", s["linkedin_post"])

    def test_apply_rejects_a_placeholder_the_page_would_print(self):
        s = {"title": "Euronews on Davos", "reports": [], "lane": "news", "source": "Euronews",
             "summary": "The board named a new chief after a long search at the Davos meeting. The Davos meeting decided the new role. "
                        "The search at the board lasted a long time and ended."}
        row = {"id": 0, "relevant": True, "fits_category": True, "topic": "Business", "company": "", "backer": "", "person": "",
               "person_role": "", "orgs": [], "figure": "", "image_query": "", "venue": "", "company_domain": "",
               "headline": "Board names a new chief after a long search", "dek": "The Davos meeting decided the {chief} role.",
               "x_post": "x", "linkedin_post": "The search at the board lasted a long time.\n\nSource: Euronews"}
        rejected = copy.apply([s], [row])
        self.assertEqual(s["copy_status"], "fallback")
        self.assertTrue(any("placeholder" in p for _, ps in rejected for p in ps))

    def test_placeholders_repeats_and_open_brackets_are_fragments(self):
        for text in ("The firm said {company} will cut jobs.", "Shares fell fell sharply on Monday.", "The bank (founded in 1890 said it will cut jobs.",
                     "Prices are TODO next week."):
            self.assertTrue(A.fragments(text), text)

    def test_ordinary_prose_is_not(self):
        for text in ("Warner Bros. before Netflix, the studio said. Shares rose 3%.", "None of the banks commented on the plan.",
                     "Apple Inc. said it will pay a dividend. The U.S. Treasury sold bonds.", 'He said "we will win" and left. It had had no effect.'):
            self.assertEqual(A.fragments(text), [], text)


class Audit(unittest.TestCase):
    BASE = {"headlines": ["Warren Buffett dies at 96; business leaders pay tribute"], "topic": "Business", "body": "Buffett led Berkshire for decades.",
            "dek": "Bill Gates and Tim Cook remember his generosity.", "created": "2026-12-02T12:00:00+00:00", "caption": "x\n\n#business",
            "links": ["https://www.wsj.com/politics/jensen-huang-tells-lawmakers-his-affair-didnt-compromise-national-security-39444170",
                      "https://www.cnbc.com/2026/12/01/tesla-recalls-vehicles-over-seat-belt-software-fault.html"]}

    def test_the_audit_holds_a_new_post_for_each_and_leaves_an_older_one(self):
        new = dict(self.BASE)
        one = dict(self.BASE, links=self.BASE["links"][:1])
        self.assertFalse(any("shares nothing with the headline" in p for p in desk.audit(one)))  # one page is the writer-side gate's job
        self.assertTrue(any("shares nothing with the headline" in p for p in desk.audit(new)))
        old = dict(self.BASE, created="2026-12-02T08:25:47+00:00")
        self.assertFalse(any("shares nothing with the headline" in p for p in desk.audit(old)))
        bodies = dict(self.BASE, links=[], body="Aboud. the attacks targeted villages.")
        self.assertTrue(any("lowercase start" in p for p in desk.audit(bodies)))
        tribute = dict(self.BASE, links=[], headlines=["Business leaders pay tribute to Warren Buffett"],
                       source_urls=["https://fortune.com/2026/12/01/warren-buffett-death-ceo-reactions-bill-gates/",
                                    "https://www.nytimes.com/2026/12/01/business/warren-buffett-death-reaction.html"])
        self.assertTrue(any("lead with a death" in p for p in desk.audit(tribute)))


class Filing(unittest.TestCase):
    def row(self, period_text, **kw):
        return dict({"text": f"Nvidia filed a 10-Q on Aug 26, 2026 showing revenue of $96.22 billion for the quarter ended {period_text}, "
                             "against $46.74 billion a year earlier.", "kind": "filing"}, **kw)

    def test_the_jul_26_quarter_is_stale_on_1_december_and_a_sep_30_quarter_is_not(self):
        ref = datetime(2026, 12, 1, 22, 13, tzinfo=timezone.utc)
        self.assertTrue(K.filing_stale(self.row("Jul 26, 2026"), ref))
        self.assertFalse(K.filing_stale(self.row("Sep 30, 2026"), ref))

    def test_period_is_read_from_the_row_the_text_or_the_evidence_and_unknown_is_stale(self):
        ref = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.assertEqual(K.filing_period({"period": "2026-09-30"}).isoformat(), "2026-09-30")
        self.assertEqual(K.filing_period({"text": "for the three months ended September 30, 2026"}).isoformat(), "2026-09-30")
        self.assertEqual(K.filing_period({"evidence": "SEC EDGAR Revenues 10-Q: 2026-07-01 to 2026-09-30 val 1"}).isoformat(), "2026-09-30")
        self.assertIsNone(K.filing_period({"text": "Nvidia's net income for that quarter was $787.0 million"}))
        self.assertTrue(K.filing_stale({"text": "Nvidia's net income for that quarter was $787.0 million"}, ref))

    def test_the_three_published_nvidia_posts_print_no_filing_line(self):
        for pid, head in (("2026-12-01-1621-1", "Jensen Huang tells lawmakers he did not believe Alice Huang was a Chinese spy"),
                          ("2026-12-01-2339-1", "Nvidia sticks with 75% revenue growth projection, CFO Kress says"),
                          ("2026-12-01-2213-2", "Cerebras stock rises 17% after Nvidia partnership")):
            c = {"type": "primary", "label": "From the filing", "source": "SEC", "url": "https://www.sec.gov/x",
                 "text": "Nvidia filed a 10-Q on Aug 26, 2026 showing revenue of $96.22 billion for the quarter ended Jul 26, 2026, "
                         "against $46.74 billion a year earlier."}
            self.assertEqual(K.line({"id": pid, "created": "2026-12-01T23:00:00+00:00", "headlines": [head], "contribution": c}), "", pid)

    def test_a_fresh_filing_still_prints_and_a_stale_row_is_not_chosen(self):
        post = {"id": "p1", "created": "2026-12-01T10:00:00+00:00", "status": "web", "company": "Netflix",
                "headlines": ["Netflix revenue jumps on subscriber growth"], "dek": "Revenue rose.", "body": "x"}
        fresh = {"text": "Netflix reported revenue of $12.87 billion for the quarter ended Sep 30, 2026, in its 10-Q filed Oct 21, 2026, "
                         "against $11.51 billion a year earlier.", "label": "U.S. Securities and Exchange Commission (EDGAR)",
                 "url": "https://www.sec.gov/Archives/edgar/data/1065280/x-index.htm", "kind": "filing", "src": "sec", "period": "2026-09-30",
                 "evidence": "SEC EDGAR Revenues CIK0001065280 10-Q filed 2026-10-21: 2026-07-01 to 2026-09-30 val 12874176000; "
                             "year earlier 2025-07-01 to 2025-09-30 val 11510307000"}
        self.assertEqual(K.primary(dict(post, context=[fresh]))["type"], "primary")
        old = dict(fresh, period="2026-07-31", text=fresh["text"].replace("Sep 30", "Jul 31"))
        self.assertIsNone(K.primary(dict(post, context=[old])))


class Archive(unittest.TestCase):
    def posts(self, n_other=12):
        """Twelve public Nvidia posts in the week before 1 Dec 18:00."""
        out = []
        for i in range(n_other):
            out.append({"id": f"2026-11-{25 + i // 4:02d}-{i:04d}-1", "created": f"2026-11-{25 + i // 4:02d}T{8 + i % 4:02d}:00:00+00:00",
                        "status": "web", "company": "Nvidia", "headlines": [f"Nvidia story number {i} about chips and exports"],
                        "dek": "Nvidia."})
        return out

    def test_the_count_is_the_records_not_the_thread(self):
        when = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)
        earlier = self.posts()
        self.assertEqual(K.report_count("Nvidia", when, earlier), 12)
        self.assertEqual(K.report_count("Nvidia", when, earlier + [dict(earlier[0], id="x", status="held")]), 12)  # held is not public
        self.assertEqual(K.report_count("Nvidia", when, earlier, exclude=earlier[0]["id"]), 11)

    def test_a_stored_third_report_over_twelve_is_restated_and_a_withdrawn_reference_drops_the_line(self):
        earlier = self.posts() + [{"id": "2026-11-30-0007-1", "created": "2026-11-30T00:07:00+00:00", "status": "published", "company": "Nvidia",
                                   "headlines": ["Nvidia CEO Jensen Huang is due to testify before Congress this week"]}]
        post = {"id": "2026-12-01-2058-1", "created": "2026-12-01T20:58:00+00:00", "headlines": ["Lutnick says Nvidia chips to China need a license"],
                "contribution": {"type": "archive", "label": "Earlier on BoardRead", "source": "BoardRead", "url": "https://boardread.news/s/x/",
                                 "ref": "2026-11-30-0007-1",
                                 "text": "BoardRead's 3rd report on Nvidia in seven days. On 30 Nov: Nvidia CEO Jensen Huang is due to testify before Congress this week."}}
        with mock.patch.object(K, "archive_posts", return_value=earlier):
            line = K.line(post)
            self.assertIn("BoardRead's 14th report on Nvidia in seven days.", line)
            self.assertNotIn("3rd", line)
            gone = [dict(p, retracted=True) if p["id"] == "2026-11-30-0007-1" else p for p in earlier]
        with mock.patch.object(K, "archive_posts", return_value=gone):
            self.assertEqual(K.line(post), "")

    def test_archive_names_the_subject_in_the_earlier_headline(self):
        post = {"id": "n", "created": "2026-12-01T20:58:00+00:00", "company": "Nvidia", "status": "web",
                "headlines": ["Nvidia creates three compliance roles ahead of Huang's hearing"], "dek": "New posts at the chipmaker."}
        tagged = {"id": "e", "created": "2026-11-30T10:00:00+00:00", "company": "Nvidia", "status": "web",
                  "headlines": ["Chip export rules tighten for compliance roles at suppliers"], "dek": "Suppliers hire compliance staff."}
        self.assertIsNone(K.archive(post, [tagged]))


class Buffett(Tmp):
    """5d: the 1 Dec cluster, replayed through the pick step, is created and states the event."""
    VARIANTS = ["Warren Buffett dies at 96, Berkshire Hathaway says", "Berkshire Hathaway says Warren Buffett has died at 96",
                "Investor Warren Buffett dies at age 96", "Business leaders pay tribute to Warren Buffett after his death at 96",
                "Berkshire Hathaway says Buffett has died", "Warren Buffett, investing legend, dies", "Buffett dies aged 96, Berkshire says"]

    def test_every_variant_passes_the_skip_and_the_risk_gate_with_nine_newsrooms(self):
        news = [f"Newsroom {i}" for i in range(9)]
        for h in self.VARIANTS:
            self.assertEqual(desk.skip_topic(h, "", 9, "Warren Buffett"), "", h)
            self.assertEqual(copy.risk_hold(h, "", news, "", "yes"), "", h)

    def test_the_same_words_about_an_unnamed_or_thinly_carried_death_stay_skipped(self):
        self.assertEqual(desk.skip_topic("Buffett dies aged 96, Berkshire says", "", 2, "Warren Buffett"), "dies")
        self.assertEqual(desk.skip_topic("John Smith dies after fall at Heathrow", "", 9, "John Smith"), "dies")
        self.assertEqual(desk.skip_topic("Three workers die in factory blaze", "", 9, "Smith"), "workers die")

    def test_pick_keeps_a_death_the_nine_newsrooms_carry(self):
        rows = []
        for i, h in enumerate(self.VARIANTS):
            m, s = desk_story(i + 1, headline=h)
            s.update(newsrooms=[f"Newsroom {k}" for k in range(9)], person="Warren Buffett", dek="Berkshire Hathaway chairman and investor.",
                     second_pass="yes", score=11.0)
            rows.append((m, s))
        picked = desk.pick([m for m, _ in rows], [s for _, s in rows], {})
        self.assertGreaterEqual(len(picked), 1)

    def test_the_story_is_created_with_the_event_stated_and_the_tribute_alone_is_not(self):
        dies = dict(BUFFETT_COPY, headline="Warren Buffett dies at 96; business leaders pay tribute")
        self.assertEqual(A.event_problems(BUFFETT, dies), [])
        self.assertTrue(A.event_problems(BUFFETT, BUFFETT_COPY))

    def test_passes_away_needs_two_newsrooms_like_every_other_death(self):
        self.assertEqual(copy.risk_class("Warren Buffett passes away at 96"), "death")


if __name__ == "__main__":
    unittest.main()
