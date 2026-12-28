"""Footage from official sources and from a subject's own accounts: everything offline, the network faked."""
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from aidaily import broll, footage as F

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)


def post(head, person="", company=""):
    return {"headlines": [head], "person": person, "company": company}


def ec_item(ref="I-1", title="Visit of Kaja Kallas to Kyiv", summary="Kaja Kallas meets Ukrainian officials in Kyiv", start="2026-12-11T10:00:00.000Z",
            holders=("European Union",), scopes=(), embargo=" ", downloadable=True):
    return {"reference": ref, "titles": [{"language": "FR", "content": "x"}, {"language": "EN", "content": f"<p>{title}</p>"}],
            "summaries": [{"language": "EN", "content": f"<p>{summary}</p>"}], "startDateTime": start, "timestamp": start,
            "copyright": {"holders": [{"language": "EN", "content": h} for h in holders], "scopes": list(scopes)}, "embargo": embargo,
            "isDownloadable": downloadable,
            "solrVideoFiles": [{"type": "H264_720", "url": "https://vod.example/720.mp4"}, {"type": "H264_1080", "url": "https://vod.example/1080.mp4"}]}


def bsky_item(text, rkey="3abc", created="2026-12-11T09:00:00.000Z", repost=False, video=True):
    it = {"post": {"uri": f"at://did:plc:x/app.bsky.feed.post/{rkey}", "record": {"text": text, "createdAt": created}, "indexedAt": created,
                   "embed": {"$type": "app.bsky.embed.video#view" if video else "app.bsky.embed.images#view", "playlist": "https://video.bsky.app/p.m3u8"}}}
    if repost:
        it["reason"] = {"$type": "app.bsky.feed.defs#reasonRepost"}
    return it


OPEN = {"scopes": [], "downloadable": True, "url": "https://vod.example/1080.mp4", "embargo": ""}


class Holders(unittest.TestCase):
    def test_the_state_departments_own_pictures_are_open_and_named(self):
        self.assertEqual(F.ecav_terms(["US Department of State"])[1], "US Department of State")
        self.assertFalse(F.ecav_check({**OPEN, "holders": ["US Department of State"]}))
        for h in (["Host G7"], ["European Union", "US Department of State"], []):
            self.assertTrue(F.ecav_check({**OPEN, "holders": h}), h)

    def test_a_companys_account_is_not_read(self):
        labels = {e["label"] for e in F.own_video_entries()}
        self.assertIn("The White House", labels)
        self.assertFalse(labels & F.commercial_accounts())
        self.assertIn("PlayStation", F.commercial_accounts())


class EcAv(unittest.TestCase):
    def run_match(self, items, p):
        with mock.patch.object(F, "_json", return_value={"items": items}):
            return F.match(p, NOW, sources=("ecav",))

    def test_an_eu_owned_video_of_the_story_matches_with_its_mp4_and_a_cc_by_credit(self):
        c, _ = self.run_match([ec_item()], post("Kallas visits Kyiv to meet Ukrainian officials", person="Kaja Kallas"))
        self.assertEqual((c["source"], c["url"], c["age"]), ("ecav", "https://vod.example/1080.mp4", "event"))
        self.assertIn("CC BY 4.0", F.credit(c))
        self.assertTrue(c["page"].endswith("/I-1"))

    def test_a_third_party_holder_a_scope_or_an_embargo_is_refused(self):
        p = post("Kallas visits Kyiv to meet Ukrainian officials", person="Kaja Kallas")
        for bad in (ec_item(holders=("European Union", "Getty")), ec_item(scopes=("music",)), ec_item(embargo="20261231 00:00:00"),
                    ec_item(downloadable=False)):
            c, log = self.run_match([bad], p)
            self.assertIsNone(c, log)

    def test_a_briefing_is_footage_when_the_source_is_official(self):
        c, _ = self.run_match([ec_item(title="Press conference by Kaja Kallas on Kyiv")], post("Kallas visits Kyiv to meet Ukrainian officials", person="Kaja Kallas"))
        self.assertIsNotNone(c)


class Bluesky(unittest.TestCase):
    P = post("Waller says he read and deleted Trump's email urging lower rates", person="Christopher Waller")

    def run_match(self, items, p, now=NOW):
        with mock.patch.object(F, "_json", return_value={"feed": items}):
            return F.match(p, now, sources=("bluesky",))

    def test_the_subjects_own_post_sharing_two_headline_words_matches(self):
        p = post("Trump says tariffs on steel and aluminium will rise", person="Donald Trump")
        c, log = self.run_match([bsky_item("President Trump signs order: tariffs on steel and aluminium rise")], p)
        self.assertEqual((c["source"], c["creator"]), ("bluesky", "The White House"))
        self.assertEqual(c["url"], "https://video.bsky.app/p.m3u8")
        self.assertEqual(c["page"], "https://bsky.app/profile/whitehouse-47.bsky.social/post/3abc")
        self.assertEqual(F.credit(c), "Video: The White House, on Bluesky")

    def test_one_shared_word_a_repost_a_photo_or_an_old_post_is_no_match(self):
        p = post("Trump says tariffs on steel and aluminium will rise", person="Donald Trump")
        text = "President Trump signs order: tariffs on steel and aluminium rise"
        self.assertIsNone(self.run_match([bsky_item("Trump tariffs")], p)[0])
        self.assertIsNone(self.run_match([bsky_item(text, repost=True)], p)[0])
        self.assertIsNone(self.run_match([bsky_item(text, video=False)], p)[0])
        c, log = self.run_match([bsky_item(text, created="2026-11-20T09:00:00.000Z")], p)
        self.assertIsNone(c)
        self.assertIn("older than a week", log[0][1])

    def test_a_story_that_names_no_registered_subject_searches_nothing(self):
        with mock.patch.object(F, "_json", side_effect=AssertionError("no request expected")):
            self.assertIsNone(F.match(post("Thailand's prime minister wins no-confidence vote"), NOW, sources=("bluesky",))[0])

    def test_short_aliases_match_case_sensitively(self):
        self.assertEqual([e["label"] for e in F.own_entries(post("Fed holds rates"))], ["Federal Reserve"])
        self.assertEqual(F.own_entries(post("The company was fed up with delays")), [])
        self.assertEqual(F.own_entries(post("WHO warns of flu wave")) [0]["label"], "World Health Organization")
        self.assertEqual(F.own_entries(post("Who wins the cup")), [])


class GovernmentNamedByCountry(unittest.TestCase):
    """13 Dec 2026: the post of the Canada-India trade deal was Carney's own, and the story never says 'Carney'."""
    DEAL = "Canada and India agree to cut or end tariffs on more than 95% of trade"
    TEXT = "Canada and India have successfully concluded negotiations on a new free trade agreement"

    def run_match(self, items, p):
        with mock.patch.object(F, "_json", return_value={"feed": items}):
            return F.match(p, NOW, sources=("bluesky",))[0]

    def test_a_story_that_names_the_country_finds_the_prime_ministers_account(self):
        self.assertEqual([e["label"] for e in F.own_entries(post(self.DEAL))], ["Mark Carney"])

    def test_the_other_named_subject_in_the_post_is_evidence(self):
        c = self.run_match([bsky_item(self.TEXT)], post(self.DEAL))
        self.assertEqual((c["source"], c["age"]), ("bluesky", "event"))
        self.assertIn("india", c["why"])

    def test_the_accounts_own_subject_alone_is_still_no_evidence(self):
        self.assertIsNone(self.run_match([bsky_item("Canada is already the best connected economy in the world")], post(self.DEAL)))
        self.assertIsNone(self.run_match([bsky_item("Prime Minister Carney meets Canada's mayors about housing")],
                                         post("Carney says Canada will launch a foreign spy agency", person="Mark Carney")))

    def test_a_post_about_another_event_is_still_refused(self):
        self.assertIsNone(self.run_match([bsky_item("India and Canada: our students and families keep this friendship alive")], post(self.DEAL)))


class Telegram(unittest.TestCase):
    PAGE = ('<div class="tgme_widget_message_wrap"><div data-post="idf_telegram/7"><div class="tgme_widget_message_text">IDF strikes '
            'weapons depot near Rafah border</div><video src="https://cdn.example/v.mp4?token=a&amp;b=1"></video>'
            '<time datetime="2026-12-12T08:00:00+00:00"></time></div></div>')

    def test_an_unconfirmed_channel_is_never_read(self):
        with mock.patch.object(F, "_get_ua", side_effect=AssertionError("no request expected")):
            self.assertIsNone(F.match(post("IDF strikes weapons depot near Rafah border"), NOW, sources=("telegram",))[0])

    def test_a_confirmed_channel_gives_its_inline_mp4(self):
        entry = {"label": "Israel Defense Forces", "aliases": ["IDF"], "telegram": "idf_telegram", "confirmed": True}
        with mock.patch.object(F, "own_entries", return_value=[entry]), mock.patch.object(F, "_get_ua", return_value=self.PAGE.encode()):
            c, _ = F.match(post("IDF strikes weapons depot near Rafah border"), NOW, sources=("telegram",))
        self.assertEqual((c["url"], c["page"]), ("https://cdn.example/v.mp4?token=a&b=1", "https://t.me/idf_telegram/7"))


class TelegramRegistry(unittest.TestCase):
    def entries(self):
        import json
        return [e for e in json.loads(F.OWN_FILE.read_text())["entries"] if e.get("telegram")]

    def test_every_confirmed_channel_has_a_proof_and_a_date(self):
        for e in self.entries():
            if e.get("confirmed"):
                self.assertRegex(e["checked"], r"^\d{4}-\d{2}-\d{2}$")
                self.assertTrue(e["note"] and e["aliases"], e)

    def test_no_channel_is_listed_twice_under_one_name(self):
        names = [e["telegram"].lower() for e in self.entries()]
        self.assertEqual(len(names), len(set(names)))

    def test_a_story_naming_an_added_ministry_finds_its_channel(self):
        found = {e["telegram"] for e in F.own_entries(post("Russian Defense Ministry says forces took a village"))}
        self.assertTrue({"mod_russia", "mod_russia_en"} <= found)


class Plumbing(unittest.TestCase):
    def test_registry_entries_are_hand_checked(self):
        import json
        for e in json.loads(F.OWN_FILE.read_text())["entries"]:
            self.assertTrue(e["page"].startswith(("https://", "http://kremlin.ru")) and  # kremlin.ru answered over http only (13 Dec 2026)
                             e["checked"] and e["aliases"] and e["label"], e)
            # a channel counts only when the institution's own site links it (that site is the recorded page) or Telegram itself
            # marks it verified (the badge on the t.me/s preview is the recorded page)
            if e.get("telegram") and e.get("confirmed"):
                self.assertTrue("t.me" not in e["page"] or (e.get("verified") is True and e["page"] == f"https://t.me/s/{e['telegram']}"), e)
            else:
                self.assertTrue(e.get("bluesky") or (e.get("telegram") and e.get("confirmed") is False), e)

    def test_dvids_search_falls_back_to_curl_when_python_has_no_ca_file(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("CERTIFICATE_VERIFY_FAILED")), \
                mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=b"<rss/>")) as run:
            self.assertEqual(F._get_ua("https://www.dvidshub.net/rss/search?q=x", F.DVIDS_UA), b"<rss/>")
        self.assertEqual(run.call_args[0][0][0], "curl")

    def test_a_date_with_no_month_is_a_year_not_a_crash(self):
        self.assertEqual(F._dt("2023-00-00").year, 2023)
        self.assertEqual(F._dt("2023-05-06").month, 5)

    def test_the_reasons_for_a_date_refusal_are_told_apart(self):
        c = {"source": "nasa", "id": "a", "title": "Roman Space Telescope mirror test", "desc": "", "date": datetime(2010, 1, 1, tzinfo=timezone.utc),
             "center": "GSFC", "creator": "NASA", "licence": "x", "page": "p"}
        with mock.patch.object(F, "nasa_candidates", return_value=[c]):
            _, log = F.match(post("Roman Space Telescope mirror test completes"), NOW, sources=("nasa",))
        self.assertIn("older than 3 years", log[0][1])

    def test_a_federal_uploader_on_commons_may_show_an_official_speaking(self):
        base = {"source": "commons", "id": "File:a", "title": "President Trump press conference on tariffs", "desc": "", "date": NOW,
                "credit": "Own work", "licence": "CC0", "restrictions": "", "url": "u", "page": "p"}
        p = post("Trump holds press conference on tariffs", person="Donald Trump")
        for creator, expect in (("The White House", True), ("Some Blogger", False)):
            with mock.patch.object(F, "commons_candidates", return_value=[dict(base, creator=creator)]):
                self.assertEqual(F.match(p, NOW, sources=("commons",))[0] is not None, expect, creator)

    def test_a_surname_in_the_clip_title_names_the_story_person(self):
        ok, _ = F.relevance(post("Appeals court rules Pentagon cannot punish Sen. Mark Kelly over video", person="Mark Kelly"),
                            "Sen. Kelly speaks on court ruling over Pentagon video", "")
        self.assertTrue(ok)
        ok, _ = F.relevance(post("Appeals court rules Pentagon cannot punish Sen. Mark Kelly over video", person="Mark Kelly"),
                            "Pentagon court ruling over video", "")
        self.assertFalse(ok)

    def test_hls_length_is_summed_from_the_largest_variant(self):
        master = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100\nlow.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=900\nhigh.m3u8\n"
        media = b"#EXTM3U\n#EXTINF:4.0,\na.ts\n#EXTINF:3.5,\nb.ts\n"
        with mock.patch.object(F, "_get", side_effect=lambda u: master if u.endswith("playlist.m3u8") else media if u.endswith("high.m3u8") else b""):
            self.assertEqual(F.hls_seconds("https://v.example/x/playlist.m3u8"), 7.5)


class Discover(unittest.TestCase):
    def test_an_official_own_post_becomes_a_clip_with_its_people_allowed_and_no_archive_label(self):
        c = {"source": "bluesky", "id": "whitehouse-47.bsky.social/3abc", "title": "t", "desc": "", "date": NOW, "creator": "The White House",
             "licence": "the account's own post", "url": "https://video.bsky.app/p.m3u8", "page": "https://bsky.app/x", "age": "event"}
        p = post("Trump signs order on tariffs")
        with mock.patch.object(F, "match", return_value=(c, [])), mock.patch.object(F, "probe", return_value=(20.0, 1280)), \
                mock.patch.object(F, "shows_people", side_effect=AssertionError("official camera: no face check")), mock.patch.object(broll, "record") as rec, \
                mock.patch("aidaily.videodesk.broadcast_overlay", return_value=(False, "clean")):
            clip = broll.discover(p, now=NOW)
        self.assertEqual((clip["url"], clip["people"], clip["seconds"]), ("https://video.bsky.app/p.m3u8", True, 20))
        self.assertEqual(broll.credit(clip), "Video: The White House, on Bluesky")
        self.assertTrue(broll.fits(clip, "Trump signs order on tariffs"))  # the audit's check: an official's people do not fail it
        rec.assert_called_once()


class TvReposters(unittest.TestCase):
    """13 Dec 2026: a senator's Bluesky clip was C-SPAN footage; Congress accounts give no footage."""

    def test_congress_accounts_give_no_footage(self):
        from aidaily import footage as F
        handles = [e.get("bluesky") or "" for e in F.own_video_entries()]
        self.assertFalse([h for h in handles if h.endswith((".senate.gov", ".house.gov"))])
        self.assertIn("whitehouse-47.bsky.social", handles)
        self.assertFalse(F.own_entries({"headlines": ["Elizabeth Warren presses Lutnick on tariffs"]}))


LIST = """<div class="entry-content lister-page">
<div class="media media_wide media__video" data-id="81600" itemscope="itemscope"><div class="media__top"><a href="/events/president/news/81600/videos" class="media__linkread"></a>
<h2 class="media__title" itemprop="name"><a
   href="/events/president/news/81600/videos">Meeting with Prime Minister of\xa0India Narendra Modi</a></h2>
<div class="media__meta"><time class="media__published" datetime="2026-12-12" itemprop="datePublished">December 12, 2026</time><div class="media__data"><i class="icon_play"></i> Video, 12 mins</div></div></div></div>
<div class="media media_narrow media__video" data-id="81601"><div class="media__top"><a href="/events/president/news/81601/videos" class="media__linkread"></a>
<h2 class="media__title"><a href="/events/president/news/81601/videos">Old speech</a></h2>
<time class="media__published" datetime="2026-10-01">October 1, 2026</time></div></div></div>"""
ITEM = """<p>All content on this site is licensed under</p><a rel="license">Creative Commons Attribution 4.0 International</a>
<div class="media__container media__container_video"><video><source type="video/mp4" src="http://static.kremlin.ru/media/events/video/en/video_low/aa.mp4" />
<source type="video/mp4" src="http://static.kremlin.ru/media/events/video/en/video_high/bb.mp4" /></video></div>"""


class Kremlin(unittest.TestCase):
    """kremlin.ru: CC BY 4.0 on every page (read 13 Dec 2026); its own camera, so people on screen are officials at work."""

    def setUp(self):
        F._PAGES.clear()
        self.addCleanup(F._PAGES.clear)

    def pages(self, item=ITEM):
        return lambda url, headers, timeout=30: (LIST if url.endswith("/multimedia/video") else item).encode()

    def match(self, p):
        with mock.patch.object(F, "_get_ua", side_effect=self.pages()):
            return F.match(p, NOW, sources=("kremlin",))

    def test_the_list_gives_id_title_page_and_day(self):
        with mock.patch.object(F, "_get_ua", side_effect=self.pages()):
            items = F.kremlin_list()
        self.assertEqual([i["id"] for i in items], ["81600", "81601"])
        self.assertEqual(items[0]["title"], "Meeting with Prime Minister of India Narendra Modi")
        self.assertEqual(items[0]["page"], "http://en.kremlin.ru/events/president/news/81600/videos")

    def test_a_story_naming_putin_matches_a_fresh_video_of_the_same_event(self):
        c, _ = self.match(post("Putin meets Indian Prime Minister Modi in Moscow", person="Vladimir Putin"))
        self.assertEqual((c["source"], c["licence"], c["age"], c["page"]), ("kremlin", "CC BY 4.0", "event", "http://en.kremlin.ru/events/president/news/81600/videos"))
        self.assertIn("kremlin", F.OFFICIAL)
        self.assertEqual(F.credit(c), "Video: kremlin.ru, CC BY 4.0. Cropped and edited.")
        self.assertEqual(F.overlay_meta(c)["tag"], "Video \u00b7 Kremlin \u00b7 12 Dec")

    def test_a_name_with_particles_is_no_evidence_of_its_own(self):
        p = post("Von der Leyen speaks in Belgrade with Serbian Acting President", person="Ursula von der Leyen")
        self.assertFalse(F.relevance(p, "Ursula von der Leyen receives Volodymyr Zelensky", "")[0])

    def test_a_story_that_does_not_name_the_president_gets_nothing_and_no_page_is_read(self):
        with mock.patch.object(F, "_get_ua", side_effect=AssertionError("read")):
            c, _ = F.match(post("Modi visits Moscow for a trade summit"), NOW, sources=("kremlin",))
        self.assertIsNone(c)

    def test_an_old_item_is_not_the_event(self):
        c, log = self.match(post("Putin gives old speech to the nation", person="Vladimir Putin"))
        self.assertIsNone(c)
        self.assertTrue(any("older than a week" in why for _, why in log), log)

    def test_the_file_is_the_high_quality_mp4_on_the_items_page(self):
        with mock.patch.object(F, "_get_ua", side_effect=self.pages()):
            self.assertEqual(F.kremlin_file({"page": "http://en.kremlin.ru/events/president/news/81600/videos"}),
                             "http://static.kremlin.ru/media/events/video/en/video_high/bb.mp4")

    def test_a_page_without_the_licence_statement_or_with_an_agency_credit_gives_no_file(self):
        c = {"page": "http://en.kremlin.ru/events/president/news/81600/videos"}
        for html in (ITEM.replace("Creative Commons Attribution 4.0", "All rights"),
                     ITEM.replace('<video>', '<p>Video: TASS</p><video>')):
            F._PAGES.clear()
            with mock.patch.object(F, "_get_ua", side_effect=self.pages(html)):
                self.assertEqual(F.kremlin_file(c), "")

    def test_an_agency_title_is_refused(self):
        self.assertTrue(F.kremlin_check({"title": "Footage by TASS: Putin at the plant"}))
        self.assertFalse(F.kremlin_check({"title": "Meeting with the Prime Minister of India"}))

    def test_broll_credit_names_source_licence_and_the_edit(self):
        clip = {"source": "kremlin", "licence": "CC BY 4.0", "author": "kremlin.ru", "age": "event"}
        self.assertEqual(broll.credit(clip), "Video: kremlin.ru, CC BY 4.0. Edited")

    def test_videodesk_lists_only_the_window_and_checks_the_file_by_the_items_page(self):
        from aidaily import videodesk as V
        with mock.patch.object(F, "_get_ua", side_effect=self.pages()):
            got = list(V.kremlin_recent(NOW, NOW - timedelta(hours=48), []))
            self.assertEqual([g["id"] for g in got], ["81600"])
            self.assertEqual(V.file_url(got[0]), "http://static.kremlin.ru/media/events/video/en/video_high/bb.mp4")
        self.assertIs(V.CHECKS["kremlin"], F.kremlin_check)
        self.assertIn("kremlin", V.SOURCES)
        self.assertNotIn("kremlin", V.SELF_PRODUCED)  # it is checked for a channel's bug like the accounts are


if __name__ == "__main__":
    unittest.main()
