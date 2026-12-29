"""Cross-posting clients: Threads, Facebook Page, Bluesky and Telegram. Standard library only.

Every client has post(post) -> {"id", "url"} and raises Missing when its secrets are not set, which the
desk treats as "not connected yet" and skips without a word. Secrets come from environment variables
(GitHub Actions secrets) and nowhere else; every error string is scrubbed of them before it can reach a
log, because the repository and its Action logs are public. Which platforms run at all is decided by
desk.json "platforms", every one off until the owner switches it on.

Text and images are built here from the same post.json Instagram uses: headline, one-line dek, the story
page on the site and the existing card/detail JPEGs. The SOURCE-comment line is Instagram-only.
"""
import json
import os
import re
import zlib
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from . import bigstory, desk, entities, metaguard, redact
from .feeds import CTX

NAMES = ("threads", "facebook", "bluesky", "telegram")

# a rate limit or block, whichever platform words it: HTTP 429, Meta codes 4/17/32/613, Bluesky RateLimitExceeded,
# Telegram flood control (retry_after)
BLOCKED = re.compile(r"HTTP 429|rate.?limit|RateLimitExceeded|retry_after|\"code\":\s*(4|17|32|613)\b|"
                     r"temporarily blocked|Action is blocked|Too Many Requests", re.I)


# the platform no longer accepts the credential: Meta OAuth code 190 (expired or revoked token), Bluesky's
# AuthenticationRequired / ExpiredToken, Telegram's 401. Retrying cannot fix it; the owner has to store a new secret.
AUTH = re.compile(r"\"code\":\s*190\b|Error validating access token|Session has expired|InvalidToken|ExpiredToken|"
                  r"AuthenticationRequired|Invalid identifier or password|\bHTTP 401\b|\"error_code\":\s*401\b|\bUnauthorized\b", re.I)

# the secret whose change ends an auth cooldown: a renewed token is tried at once, not a day later
CREDENTIAL = {"threads": "THREADS_TOKEN", "facebook": "FB_PAGE_TOKEN", "bluesky": "BSKY_APP_PASSWORD", "telegram": "TG_BOT_TOKEN"}


def fingerprint(name):
    """Eight hex characters of the SHA-256 of the platform's credential: enough to notice a new secret, nothing
    that helps anyone guess it."""
    import hashlib
    v = os.environ.get(CREDENTIAL.get(name, ""), "")
    return hashlib.sha256(v.encode()).hexdigest()[:8] if v else ""


def _same_line(a, b):
    return " ".join((a or "").split()).casefold() == " ".join((b or "").split()).casefold()


# secrets that name an account rather than unlock it; kept readable in errors
PUBLIC_IDS = ("THREADS_USER_ID", "FB_PAGE_ID", "BSKY_HANDLE", "TG_CHANNEL")


class Missing(RuntimeError):
    """The platform's secrets are not set."""


class PlatformError(RuntimeError):
    pass


# text

def _fit(head, detail, tail, limit, measure=len):
    """headline, detail, then tail, within limit. The detail gives way first, then the headline; the tail never does."""
    def build(h, d):
        return "\n\n".join(x for x in (h, d, tail) if x)

    def clip(text, room, whole=False):
        if measure(text) <= room:
            return text
        # whole sentences first: a cut sentence can say something else ("rose to $3.5…" for "$3.5 billion")
        sents = _sentences(text)
        while len(sents) > 1 and measure(" ".join(sents)) > room:
            sents.pop()
        if measure(" ".join(sents)) <= room:
            return " ".join(sents)
        if whole:   # the detail is whole sentences or nothing: Bluesky showed Huang's dek cut at "and says…" (10 Dec 2026)
            return ""
        words = text.split()
        while words and measure(" ".join(words) + "…") > room:
            words.pop()
        # nor a cut that ends on a figure or a small word ("rose to …"), or leaves a comma before the ellipsis
        while words and (re.search(r"\d", words[-1]) or words[-1].lower() in desk.TRAIL_WORDS):
            words.pop()
        return (" ".join(words).rstrip(",;:-–—") + "…") if words else ""

    text = build(head, detail)
    if measure(text) <= limit:
        return text
    room = limit - measure(build(head, "")) - 2
    if detail and room > 20:
        text = build(head, clip(detail, room, whole=True))
        if measure(text) <= limit:
            return text
    return build(clip(head, limit - measure(tail) - 2), "")


def _with_ticker(post, text, limit, measure=len):
    """Adds "(NASDAQ: NVDA)" right after the first mention of the story's company when the text still fits the
    platform's limit; otherwise the text is returned as it was. Only the company's full name is matched, so a
    headline that names "Norse" alone never gets the ticker of "Norse Atlantic"."""
    co = (post.get("company") or "").strip()
    tk = entities.proven(co, post.get("ticker"))
    if not tk or not co:
        return text
    label = entities.ticker_text(tk)
    if not label or label in text:  # already carried, however it was written
        return text
    for m in re.finditer(r"(?<!\w)" + re.escape(co) + r"(?!\w)", text, re.I):
        after = text[m.end():]
        # not before a possessive ("Morgan Stanley (NYSE: MS)'s Wilson", audit 2026-12-02): the next mention takes it, or none
        if after.startswith(("'s", "\u2019s", "\u2019 ", "' ")) or re.match(r"[\u2019']\s", after) or after.startswith(" ("):
            continue
        # nor inside a quotation: the ticker is BoardRead's, never the speaker's
        before = text[:m.start()]
        if before.count('"') % 2 or before.count("\u201c") > before.count("\u201d"):
            continue
        if re.match(r"(?:Archive photos?|Logo): ", before.rsplit("\n", 1)[-1]):   # nor in a photo or logo credit
            continue
        longer = f"{text[:m.end()]} ({label}){after}"
        return longer if measure(longer) <= limit else text
    return text


def story_page(post, channel=None):
    return desk.story_url(post["id"], channel)


def photo_credit(post):
    """The photo credit in one short line ("Archive photo: A. Author, CC BY 4.0, edited."), "" without a photo. The card shows none
    (owner, 10 Dec 2026), so every platform's text carries it: CC BY asks for the author, the licence and that the photo was changed."""
    line = desk.photo_line(post)
    line = re.sub(r" Archive photos? from before this event\.", "", line).replace(", via Wikimedia Commons", "")
    return re.sub(r"^Photo(s?): ", r"Archive photo\1: ", line)


def _tail(post, link):
    """The sources address, the photo credit, then the AI line when it is on: the tail never gives way to the text (_fit)."""
    return "\n".join(x for x in (f"Sources: {link}", photo_credit(post), desk.ai_line()) if x)


def _head(post):
    return post["headlines"][0]


def _utf8(text):
    return len(text.encode("utf-8"))


# a full stop after these is not the end of a sentence: "21 million U.S. users" was cut at "U.S." on Bluesky
ABBREV = re.compile(r"(?:^|[\s(])(?:[A-Z](?:\.[A-Z])*|Mr|Mrs|Ms|Dr|Prof|Inc|Corp|Co|Ltd|St|No|Jr|Sr|vs|Gov|Sen|Rep|Gen|"
                    r"Lt|Col|Capt|Sgt|Jan|Feb|Mar|Apr|Aug|Sept?|Oct|Nov|Dec)\.$")


def _sentences(text):
    # a sentence may end inside its closing quote: 'He said "we will win." The team left.' is two
    parts = [x for x in re.split(r"(?<=[.!?])\s+|(?<=[.!?][\"”’])\s+", (text or "").strip()) if x]
    out = []
    for x in parts:
        if out and (ABBREV.search(out[-1]) or x[:1].islower()):
            out[-1] += " " + x
        else:
            out.append(x)
    return out


# a sentence that leans on one the post does not carry: "She also discusses...", "...following those findings."
DANGLING = re.compile(r"^(?:she|he|it|its|they|their|his|her|this|these|that|such|also|meanwhile|however|but|and|so|"
                      r"both|the report|the statement|the move|the decision)\b|\bthose\b", re.I)
CONTENT_STOP = set("""about after also among and are been being but can could for from had has have her his into its more
most new not now one our out over said says she than that the their them then there these they this those two was
were what when where which while who will with would year years week weeks you""".split())


def _standalone(sentence):
    return len(sentence.split()) >= 6 and not DANGLING.search(sentence.strip())


def _stems(text):
    return {w[:5] for w in re.findall(r"[a-z0-9]+", text.casefold()) if len(w) >= 3 and w not in CONTENT_STOP}  # ECB, IMF, Fed count


def _words(text):
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def why_it_matters(post, count=3):
    """Up to `count` sentences from the existing dek and body, without a model call. A sentence that mostly
    repeats the headline or an earlier pick is dropped (the body usually opens by restating the headline), and so is
    one that points at something the post does not say or, from the body, shares no word with the headline."""
    head, picked = _words(_head(post)), []
    topic = _stems(_head(post))
    dek = _sentences(post.get("dek"))
    for s in dek + _sentences(post.get("body")):
        w = _words(s)
        if not w or any(len(w & other) / len(w) >= 0.6 for other in [head] + [_words(x) for x in picked]):
            continue
        # the same fact in other words ("1Password says it was hacked in a recent data breach" under a headline and dek
        # that hold the breach): the content stems of the headline, dek and earlier picks together give it away
        mine = _stems(s)
        if mine and s not in dek and len(mine & _stems(" ".join([_head(post), post.get("dek") or "", *picked]))) / len(mine) >= 0.8:
            continue
        # a sentence must stand on its own, and a body sentence must share a word with the headline: an unrelated
        # line about Latvian fighter jets once went out under a headline about Zelenskyy
        if not _standalone(s) or (s not in dek and not (_stems(s) & topic)):
            continue
        picked.append(s)
        if len(picked) == count:
            break
    return picked


def payload_text(post, name):
    """The main text this platform's client composes for the post (the one the caption lint reads)."""
    build = {"threads": threads_text, "facebook": facebook_text, "telegram": telegram_caption,
             "bluesky": lambda p: bluesky_text(p)[0]}.get(name)
    return build(post) if build else ""


def payload_problems(post, name):
    """The caption lint over the platform's own text: empty means it may go out as composed."""
    from . import captionlint
    text = payload_text(post, name)
    return captionlint.payload_problems(post, name, text) if text else []  # no text of its own: nothing to lint


def threads_question(post):
    """One plain question that invites a reply, on every second Threads post (hash of the id, so a rerun repeats
    itself): Meta says replies are almost half of Threads views. One approved line per topic in desk.json
    threads_questions, never a call to like, share or tag, never on a topic without one. Off with growth.threads_question."""
    if not desk.growth("threads_question") or zlib.crc32(post["id"].encode()) % 2 or desk.solemn(post):
        return ""  # never under a death or a tribute: a question to the readers is no place there
    from . import captionlint
    line = (desk.CONFIG.get("threads_questions") or {}).get(post.get("topic") or "", "")
    return line if captionlint.question_ok(line) else ""  # "What should the next report on this answer?" went out on 6 posts


REPLY_LINE = "If a figure here is wrong or missing, reply with the correct one and we will check it against the source."
REPLY_LINE_COMPANY = ("If you work at {name} and a figure here is wrong or missing, reply with the correct one and we will "
                      "check it against the source.")


def threads_reply_line(post):
    """One plain line that invites a reply with something useful (a correction, a missing figure), on at most one Threads
    post per UTC day: the first post that asks claims the day in state/threads-reply-line.json, and the same post asking
    again (a rerun) gets it again. No question, no call to like, share or follow. Off with growth.threads_reply_line,
    which is its own switch and never turns on threads_question."""
    if not desk.growth("threads_reply_line") or desk.solemn(post):  # never under a death: it is no place to ask for figures
        return ""
    path = desk.STATE / "threads-reply-line.json"
    day = f"{desk.now():%Y-%m-%d}"
    got = desk._load(path, {})
    if got.get("day") == day and got.get("post") != post["id"]:
        return ""
    if got.get("day") != day:
        desk._save(path, {"day": day, "post": post["id"]})
    name = " ".join((post.get("company") or "").split())
    if name and name.casefold() in f"{_head(post)} {post.get('dek') or ''}".casefold() and len(name) <= 40:
        return REPLY_LINE_COMPANY.format(name=name)
    return REPLY_LINE


def _first_word(sentence):
    return re.sub(r"\W+", "", (sentence or "").split(" ", 1)[0]).casefold()


def _distinct_openers(head, sentences):
    """The sentences that do not open with the word an earlier line opens with: "Burnham tells Parliament ... Burnham says
    ... Burnham warns ..." is one line said three times (audit 2026-12-02). A word like "The" or "A" is no repeat."""
    seen = {_first_word(head)}
    out = []
    for s in sentences:
        w = _first_word(s)
        if w in seen and w not in CONTENT_STOP and len(w) > 3:
            continue
        seen.add(w)
        out.append(s)
    return out


def full_name_first(post, text):
    """The text with the story's person written in full at the first mention that names only the surname: "Michal suggests
    other countries could follow" gives the reader no first name or role (audit 2026-12-02). Nothing changes when the full
    name is already there, the person has one name, or the surname never stands alone."""
    person = " ".join((post.get("person") or "").split())
    if len(person.split()) < 2 or person.casefold() in text.casefold():
        return text
    last = person.split()[-1]
    # a surname that is also a company or organisation the story names ("Ford" for Doug Ford and Ford Motor) is the company
    others = " ".join([post.get("company") or "", *(post.get("orgs") or [])]).casefold()
    if re.search(r"(?<!\w)" + re.escape(last.casefold()) + r"(?!\w)", others):
        return text
    m = re.search(r"(?<![\w'\u2019-])" + re.escape(last) + r"(?!\w)", text)
    if not m:
        return text
    return f"{text[:m.start()]}{person}{text[m.end():]}"


def threads_text(post, photo=True):
    """One hook, then at most one more line: the headline, what BoardRead added (contribution.py, "BoardRead check: ...")
    or else one sentence of the story that does not open like the headline, then the AI line when it is on. The card goes
    with it as the image. No link: Threads shows links poorly in the main post, so the story page goes in a reply. 500
    characters, emoji counted by UTF-8 bytes; the topic goes in topic_tag, not as a hashtag in the text.
    The surname alone is written in full at its first mention (full_name_first). `photo` False: a text-only post, with no photo to credit."""
    from . import contribution
    head, tail = _head(post), "\n".join(x for x in (photo_credit(post) if photo else "", desk.ai_line()) if x)
    ask = threads_reply_line(post) or threads_question(post)
    added = contribution.line(post)
    sentences = why_it_matters(post, 2) or [x for x in _sentences(post.get("dek"))[:1] if _standalone(x)]
    sentences = _distinct_openers(head, [x for x in sentences if not added or x not in added])[:1 if added else 2]
    while sentences or added or ask:  # the newsrooms' sentences give way first, then BoardRead's line, then the ask, before any word is cut
        text = full_name_first(post, "\n\n".join(x for x in (head, added, " ".join(sentences), ask, tail) if x))
        if _utf8(text) <= 500:
            return _with_ticker(post, text, 500, _utf8)
        if sentences:
            sentences = sentences[:-1]
        elif added:
            added = ""
        else:
            ask = ""
    return _with_ticker(post, _fit(head, "", tail, 500, measure=_utf8), 500, _utf8)


def threads_reply_text(post):
    return f"Sources: {story_page(post, 'threads')}"


def threads_plain_reply_text(post):
    """The source reply without a link, for the one retry after Threads refused the linked one: the newsrooms by
    name and where the story lives."""
    from . import outlets
    names = outlets.newsrooms(post)[:3]
    lead = f"Sources: {', '.join(names)}." if names else "Sources are named and linked"
    return f"{lead} Full story on {desk.brand_domain()}" if names else f"{lead} on {desk.brand_domain()}"


def threads_entity_tag(post):
    """The story's main company or person as the one topic tag, when the name stands in its headline or dek (so the tag
    names what the post is about, not a section): 2 to 50 characters, letters, digits, spaces, apostrophes and hyphens.
    "" otherwise, and the section tag is used. Off with growth.threads_entity_tag."""
    if not desk.growth("threads_entity_tag"):
        return ""
    about = f"{_head(post)} {post.get('dek') or ''}".casefold()
    for name in (post.get("company"), post.get("person")):
        name = " ".join((name or "").split())
        if 2 <= len(name) <= 50 and re.fullmatch(r"[\w][\w '\u2019-]*", name) and name.casefold() in about:
            return name
    return ""


def threads_tag(post):
    """One topic tag (Threads uses a single one): 1-50 characters, no periods or ampersands. desk.json
    threads_topic_tags may name a Threads community tag per topic (it can hold spaces); else the hashtag word."""
    topic = post.get("topic") or ""
    entity = threads_entity_tag(post)
    if entity:
        return entity
    tag = (desk.CONFIG.get("threads_topic_tags") or {}).get(topic) or desk.CONFIG["topic_tags"].get(topic, "").lstrip("#")
    return re.sub(r"[.&]", "", tag)[:50]


# what a story must be about for a finance feed's tag to fit it (audit 2026-12-02: #Investing on a layoff story, a patent
# ruling and an airline stake; #Markets on a China investment advisory). Tested on the headline and the dek.
FEED_TAG_NEEDS = {
    "Investing": re.compile(r"\b(?:stocks?|shares?|equit(?:y|ies)|investors?|earnings|dividends?|buybacks?|IPOs?|valuation|"
                            r"market (?:value|cap)|profits?|revenues?|bonds?|funds?|ETFs?|short sellers?|rall(?:y|ies)|sell-?off)\b", re.I),
    "Markets": re.compile(r"\b(?:markets?|stocks?|shares?|indices|index|S&P|Nasdaq|Dow|FTSE|DAX|Nikkei|Sensex|yields?|bonds?|"
                          r"currenc(?:y|ies)|dollar|euro|yen|sterling|oil|crude|Brent|gold|commodit\w+|rates?|inflation|"
                          r"traders?|investors?|sell-?off|rall(?:y|ies))\b", re.I),
}


def bluesky_tag(post):
    """At most one tag, and only one a finance feed follows (desk.json bluesky_feed_tags: #Markets, #Investing; E082,
    2026-11-30): a topic without one gets no tag, never #Politics or #WorldNews. The topic's tag goes on only when the
    headline or dek is about what the tag's feed carries (FEED_TAG_NEEDS); else the tag is the company's common name when
    the headline names it (desk._tag), else none: a wrong tag reaches the wrong readers."""
    tag = re.sub(r"[^A-Za-z0-9_]", "", (desk.CONFIG.get("bluesky_feed_tags") or {}).get(post.get("topic") or "") or "")
    if not tag:
        return ""
    seen = f"{_head(post)} {post.get('dek') or ''}"
    need = FEED_TAG_NEEDS.get(tag)
    if not need or need.search(seen) or (tag == "Markets" and post.get("topic") == "Markets"):
        return tag
    co = (post.get("company") or "").strip()
    from . import copy
    if co and re.search(r"(?<!\w)" + re.escape(co) + r"(?!\w)", _head(post), re.I) and not copy.GOVERNMENT.search(co):
        return desk._tag(co).lstrip("#")
    return ""


def cashtag(post):
    """"$NVDA" for a stock story, or "". Bluesky's own composer makes a tag facet of $ and 1-5 letters or digits,
    the first a letter, and stores the tag with its $ (atproto packages/api/src/rich-text/detection.ts, read
    2026-11-30); a symbol outside that, such as "BRK.B", gets none."""
    sym = ((entities.proven(post.get("company"), post.get("ticker")) or {}).get("symbol") or "").upper()
    return f"${sym}" if re.fullmatch(r"[A-Z][A-Z0-9]{0,4}", sym) else ""


def _tag_facet(text, tag):
    """app.bsky.richtext.facet#tag over "#tag" at the end of text (byte offsets, tag without the #)."""
    end = len(text.encode("utf-8"))
    return {"index": {"byteStart": end - len(tag.encode("utf-8")) - 1, "byteEnd": end},
            "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": tag}]}


def _plus_tag(text, tag, limit=300, cash=""):
    """text with one closing line of "$CASH #tag" (either may be absent) when it fits, and its facet list."""
    words = [w for w in (cash, f"#{tag}" if tag else "") if w]
    if not words or len(f"{text}\n\n{' '.join(words)}") > limit:
        return text, []
    text = f"{text}\n\n{' '.join(words)}"
    facets, at = [], len(text.encode("utf-8")) - len(" ".join(words).encode("utf-8"))
    for w in words:
        n = len(w.encode("utf-8"))
        facets.append({"index": {"byteStart": at, "byteEnd": at + n},
                       "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": w.lstrip("#")}]})
        at += n + 1
    return text, facets


BLUESKY_AI_LINE = "Written by AI."


def bluesky_ai_line():
    """The short AI line while the caption AI-line switch is on (owner, 12 Dec 2026: short form on Bluesky)."""
    return BLUESKY_AI_LINE if desk.ai_line() else ""


def bluesky_text(post):
    """(text, facets) for a link-card post. The card under the post shows the headline as its title and the dek as
    its description, so the text says neither: it gives the next fact, then one topic tag (roadmap 2026-11-27:
    the headline twice, in the text and the card, read as filler). With no such sentence the headline stands
    alone. 300 graphemes; len() counts code points, never fewer. Alt text: app.bsky.embed.external has no alt
    field, so the card's title and description are the text alternative."""
    from . import contribution
    claim, credit = bluesky_claim(post), photo_credit(post)
    # owner, 12 Dec 2026: the AI line goes in the post itself, short form (EU AI Act Art. 50(4)-(5): at first exposure,
    # not only in the bio); it sits in the foot, so the budgets below trim the claim, never the label
    lines = [x for x in (bluesky_ai_line(), credit) if x]
    foot = "\n\n" + "\n".join(lines) if lines else ""
    # what BoardRead added: its label says whose line it is, so it need not name the subject. Under the cover's claim it is
    # the second line; with no claim of its own it stands alone, the card's title being the headline
    added = contribution.line(post)
    if added and claim != _head(post) and len(claim) + 2 + len(added) + len(foot) <= 280:
        return _plus_tag(f"{claim}\n\n{added}{foot}", bluesky_tag(post), cash=cashtag(post))
    if added and len(added) + len(foot) <= 280 and claim == _head(post):
        return _plus_tag(added + foot, bluesky_tag(post), cash=cashtag(post))
    # never a sentence from the middle of the article: "Apple filed the amended lawsuit on Monday in federal court in San
    # Jose." led a post because it was the next fact (audit 2026-12-02). The claim the cover prints, else the headline.
    return _plus_tag(claim[:300 - len(foot)] + foot, bluesky_tag(post), cash=cashtag(post))


def bluesky_claim(post):
    """The line the cover prints (post["cover"]: the story's claim in the cover's own words), else the headline. The link
    card under the post carries the headline and the dek, so the claim is the one thing the text adds."""
    cover = " ".join((post.get("cover") or "").split())
    return cover if cover and cover.casefold() != _head(post).casefold() else _head(post)


def subjects(post):
    """Who the story is about: the company, the person and the organisations on the record, else the capitalised
    words of the headline after its first (the first is capitalised anyway)."""
    named = [n for n in (post.get("company"), post.get("person"), *(post.get("orgs") or [])) if n]
    if named:
        return named
    return [w for w in re.findall(r"[A-Z][\w&'.-]+", _head(post))[1:] if len(w) > 2 and w not in ("The", "And", "For")]


def names_subject(post, sentence):
    """Whether the sentence names the story's subject (any of subjects(), or its first word, e.g. "Nvidia" for
    "Nvidia Corp"). A story with no subject on record passes."""
    names = subjects(post)
    low = sentence.lower()
    return not names or any(re.search(r"(?<!\w)" + re.escape(n.split()[0].lower()) + r"(?!\w)", low) for n in names)


def bluesky_video_text(post):
    """(text, facets) for a video post: there is no link card, so the story address goes in the text as a link
    facet (docs.bsky.app/docs/advanced-guides/post-richtext: byteStart and byteEnd count UTF-8 bytes). 300
    graphemes, the headline kept whole before the sentence."""
    url = story_page(post, "bluesky")
    credit = photo_credit(post)
    tail = (f"{bluesky_ai_line()}\n" if bluesky_ai_line() else "") + (f"{credit}\n" if credit else "") + f"Sources: {url}"   # the address stays last: its link facet is counted from the end
    dek = post.get("dek") or ""
    # the dek's first sentence, never one from the middle of the article; the headline stays whole
    extra = [x for x in _sentences(dek) if _standalone(x) and not _same_line(x, _head(post))][:1]
    text = _fit(_head(post), " ".join(extra), tail, 300)
    if not text.endswith(tail):
        text = _fit(_head(post), "", tail, 300)
    start = len(text.encode("utf-8")) - len(url.encode("utf-8"))
    facets = [{"index": {"byteStart": start, "byteEnd": start + len(url.encode("utf-8"))},
               "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]}] if text.endswith(url) else []
    text, tag = _plus_tag(text, bluesky_tag(post), cash=cashtag(post))
    return text, facets + tag


def bluesky_description(post):
    return post.get("dek") or post.get("body") or ""


def _long_text(post, limit, channel=None):
    return _with_ticker(post, _fit(_head(post), post.get("body") or post.get("dek", ""), _tail(post, story_page(post, channel)), limit), limit)


def is_breaking(post):
    return (post.get("score") or 0) >= desk.CONFIG["breaking_score"]


def _h(text):
    import html
    return html.escape(text or "", quote=True)


DIVIDER = "———"


def digest_text(posts, day=None):
    """The evening digest for Telegram (parse_mode HTML), the same shape every evening (E099, 2026-11-30, after the
    Groww Digest): the bold title (find_digest matches it, so it stays), the date, a divider, one arrow line per
    article with the headline as the link, a divider, then the channel's address and the brand's other places."""
    when = day or desk.now()
    lines = ["<b>Today on BoardRead</b>", f"{when:%A} {when.day} {when:%B %Y}", DIVIDER]
    lines += [f'→ <a href="{_h(story_page(p, "telegram"))}">{_h(_head(p))}</a>' for p in posts]
    foot = [_h(desk.CONFIG["telegram_sign_off"])] if desk.CONFIG.get("telegram_sign_off") else []
    return "\n".join(lines + [DIVIDER] + foot + [_h(x) for x in cross_links("telegram")]).rstrip()


def cross_links(here):
    """One closing line naming the brand's other places, for digests: the site and the channels that have an address."""
    others = [a for a in desk.CONFIG.get("accounts", []) if a.get("url") and a["name"].lower() != here]
    if not others:
        return []
    return [f"Every story: {desk.CONFIG['site_url']}", "Also on " + ", ".join(f"{a['name']} {a['url']}" for a in others)]


def telegram_tag(post):
    """The topic as one hashtag: Telegram's post search finds channel posts by hashtag. The Europe lane's pick (E098)
    carries #europe in its place, so its reach is read apart from the section's."""
    if post.get("region") == "europe":
        return "#europe"
    return desk.CONFIG["topic_tags"].get(post.get("topic") or "", "")


def facebook_skip(post):
    """Why a post stays off the Facebook Page, or "": only the day's most important stories go there."""
    if not bigstory.meets(post, desk.facebook_min_score_now()):
        return "below facebook_min_score"
    if desk.platform_sent_last_24h("facebook") >= desk.CONFIG["facebook_daily_max"] and not bigstory.has_place(post):
        return "above facebook_daily_max"
    return ""


def _visible(text):
    """Length as Telegram counts a caption: after the HTML entities are parsed."""
    import html
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)))


def telegram_caption(post):
    """A channel post in the house style of news channels (parse_mode HTML): the headline in bold, two sentences
    at most, then one quiet line with the sources link and the topic hashtag (Telegram's post search
    finds channel posts by hashtag). 1024 characters as Telegram counts them, after the markup."""
    from . import outlets
    # newsrooms only: "Per Bloomberg, Techmeme" named an aggregator, "New York Times, The New York Times" one paper twice
    names = [n.lstrip("@") for n in outlets.newsrooms(post)][:3]
    per = f"Per {', '.join(_h(n) for n in names)}" if names else ""
    link = f'<a href="{_h(story_page(post, "telegram"))}">Sources</a>'
    tag = telegram_tag(post)
    foot = " · ".join(x for x in (per, link, tag) if x)
    if photo_credit(post):
        foot += f"\n{_h(photo_credit(post))}"
    if desk.CONFIG.get("telegram_sign_off"):  # E094, 2026-11-30: every post ends with the channel's address
        foot += f"\n{_h(desk.CONFIG['telegram_sign_off'])}"
    if desk.ai_line():  # the AI line stays the quiet last line
        foot += f"\n{_h(desk.ai_line())}"
    head = _with_ticker(post, _head(post), 300)
    sentences = why_it_matters(post, 2) or [x for x in _sentences(post.get("dek"))[:1] if _standalone(x)]
    while True:
        text = "\n\n".join(x for x in (f"<b>{_h(head)}</b>", _h(" ".join(sentences)), foot) if x)
        if _visible(text) <= 1024 or not sentences:
            break
        sentences = sentences[:-1]
    if _visible(text) > 1024:  # a headline no newsroom would write; cut it rather than lose the foot
        room = 1024 - _visible(foot) - 4
        text = f"<b>{_h(head[:room - 1].rsplit(' ', 1)[0])}…</b>\n\n{foot}"
    return text


def facebook_text(post):
    """A short Page post above the link preview: the headline, one or two sentences, then the
    sources address. No hashtags: they do nothing on a Page. The preview (title, image) comes from the article
    page's Open Graph tags, so the text does not repeat the dek the preview shows."""
    dek = post.get("dek") or ""
    extra = [x for x in why_it_matters(post, 2) if not _same_line(x, dek)] or [x for x in _sentences(dek)[:1] if _standalone(x)]
    return _with_ticker(post, _fit(facebook_lede(post), " ".join(extra), _tail(post, story_page(post, "facebook")), 700), 700)


def facebook_link_text(post):
    """The message above a link preview: the lede (facebook_lede), one fact the dek does not give, then the address
    (find() looks for it). E101 puts the lede first although the preview repeats the headline."""
    dek = post.get("dek") or ""
    extra = [x for x in why_it_matters(post, 2) if not _same_line(x, dek) and not _same_line(x, _head(post))][:1]
    return _with_ticker(post, _fit(facebook_lede(post), " ".join(extra), _tail(post, story_page(post, "facebook")), 700), 700)


def facebook_lede(post):
    """Sentence one of every Facebook caption (E101, 2026-11-30): the headline as a sentence, which names the subject
    and carries the number, under FACEBOOK_LEDE characters; a longer one is cut at a word."""
    head = _head(post).rstrip()
    if len(head) > FACEBOOK_LEDE:
        head = head[:FACEBOOK_LEDE - 1].rsplit(" ", 1)[0].rstrip(",;:")
    # a headline that ends in a quoted question or an ellipsis already ends: no 'the end?".' or '….'
    return head if re.search(r"[.!?…][\"'”’)]?$", head) else f"{head}."


FACEBOOK_LEDE = 120


def log_link_experiment(post, fb_id):
    """E102: every Facebook link post is one row of an experiment (Meta has tested a link cap on Pages), so a Page notice or a
    reach drop can be read against the posts that preceded it. Notices are added to the row by hand. Never fails a send."""
    try:
        path = desk.STATE / "fb-link-experiment.json"
        rows = desk._load(path, [])
        rows.append({"at": desk.now().isoformat(timespec="seconds"), "post": post["id"], "fb_id": fb_id, "notice": None})
        desk._save(path, rows[-200:])
    except (OSError, ValueError, KeyError):
        pass


def image_shows_photo(post):
    """True when the image a platform gets (the article's share card, else the first card) carries the stored photo. The share
    card is drawn with the photo only when site.shows_photo says so, and a type, brief or number card has none. Bluesky
    3n3mtsbpa622q (2026-12-01) described "A bulk carrier at a grain terminal" under a black type-only card."""
    from . import site
    return bool(post.get("photo_file")) and site.shows_photo(post)


def _image_alt(post):
    """Alt text for the image that is uploaded: its headline, then what the photo shows only when that image carries the
    photo and the description is English and written for it (photometa.platform_description), never a file name."""
    from . import photometa
    seen = photometa.platform_description(post) if image_shows_photo(post) else ""
    return f"{_head(post)}. {seen}"[:1000] if seen else _head(post)


def _images(post):
    return [desk.media_url(post["id"], c) for c in post["cards"]]


SHORT_HOURS = 24  # a story's Short goes to a platform that has not carried the story yet, while the story is this fresh


def short_for(post):
    """The story's narrated Short (the YouTube Short, or the Instagram Reel built from it) as a video for this platform,
    or None. Only a video that went out: one YouTube took (shorts.json has its video id) or one Instagram published
    (trial-reels.json has its media id), so it has passed the video gate and the QA judge. The 9:16 file on the media
    branch, its first key frame as the cover (the story's thumbnail when the lane kept none). Owner, 12 Dec 2026: the
    Shorts went to YouTube and Instagram only, never to Telegram, Bluesky, Threads or Facebook."""
    if not desk.growth("short_crosspost"):
        return None
    pid = post.get("id", "")
    rec = desk._load(desk.STATE / "built-videos.json", {}).get(pid)
    if not rec or "/" not in rec.get("file", ""):
        return None
    try:
        if desk.now() - datetime.fromisoformat(rec["at"]) > timedelta(hours=SHORT_HOURS):
            return None
    except (KeyError, ValueError):
        return None
    folder, name = rec["file"].rsplit("/", 1)
    if rec.get("lane") == "short":
        out = bool(((desk._load(desk.STATE / "shorts.json", {}).get("attempted") or {}).get(pid) or {}).get("video_id"))
        cover = desk.media_url(folder, "frame1.jpg")
    else:
        out = any(r.get("post") == pid and r.get("id") == folder and r.get("media_id")
                  for r in desk._load(desk.STATE / "trial-reels.json", {}).get("reels") or [])
        cover = desk.media_url(pid, "thumb.jpg")
    if not out:
        return None
    return {"url": desk.video_url(folder, name), "cover": cover, "height": 1920, "short": True}


def video_for(post, name):
    """The video this platform gets for the post, or None (the stills go): the story's narrated Short when one went out
    (short_for), else the post's video card. The card's record and checks are Instagram's (desk.video_problems): the
    post's own licensed photo, the file that passed the spec when it was rendered."""
    if not desk.video_cfg("on") or not (desk.video_cfg("platforms") or {}).get(name):
        return None
    short = short_for(post)
    if short:
        return short
    v = post.get("video")
    if not v or desk.video_problems(post):
        return None
    return {"url": desk.video_url(post["id"], v["file"]), "cover": desk.media_url(post["id"], v["cover"]),
            "height": CV_HEIGHT.get(v.get("shape"), 1350)}


CV_HEIGHT = {"card": 1350, "reel": 1920}


class VideoFailed(PlatformError):
    """The video was refused before anything was published: the stills go out in the same send."""


def refused(e):
    """An HTTP 4xx answer is a refusal: nothing went out. A network error or a 5xx may have reached the platform,
    so it is never treated as safe to send again."""
    return bool(re.search(r"HTTP 4\d\d", str(e)))


# http

class Client:
    secrets = ()  # env var names; the values are scrubbed from every error

    def __init__(self, opener=urllib.request.urlopen, sleep=time.sleep):
        self.opener = opener
        self.sleep = sleep
        self.env = {k: os.environ.get(k, "") for k in self.secrets}
        if not all(self.env.values()):
            raise Missing(", ".join(self.secrets))
        if self.env.get("BSKY_HANDLE"):
            self.env["BSKY_HANDLE"] = self.env["BSKY_HANDLE"].strip().lstrip("@")

    def _scrub(self, text):
        # identifiers (THREADS_USER_ID is "me") are not credentials: replacing them garbled every error message
        creds = [v for k, v in self.env.items() if v and k not in PUBLIC_IDS and len(v) >= 4]
        for v in sorted(creds, key=len, reverse=True):
            text = text.replace(v, "<secret>").replace(urllib.parse.quote(v, safe=""), "<secret>")
        return redact.scrub(text)

    def _open(self, req, label):
        try:
            metaguard.guard(req.full_url)  # Facebook and Threads: nothing is sent while Meta has the app blocked
        except metaguard.MetaBlocked as e:
            raise PlatformError(f"{label}: {e}") from None
        try:
            with self.opener(req, timeout=60, context=CTX) as r:
                data = r.read()
                metaguard.record_usage(req.full_url, getattr(r, "headers", None))
                return data
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if metaguard.is_meta(req.full_url):
                metaguard.note(body)
            raise PlatformError(self._scrub(f"{label}: HTTP {e.code}: {body[:400]}")) from None
        except urllib.error.URLError as e:
            raise PlatformError(self._scrub(f"{label}: {e.reason}")) from None

    def form(self, method, url, params, label):
        if method == "GET":
            req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), method="GET")
        else:
            req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode(), method=method)
        return json.loads(self._open(req, label))

    def json(self, url, body, label, headers=None):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **(headers or {})})
        return json.loads(self._open(req, label))

    def fetch(self, url):
        return self._open(urllib.request.Request(url), "fetch image")

    name = ""

    def post(self, post):
        """The video card when the post has one and this platform takes video (desk.json video.platforms), else the
        stills. A video refused before publishing falls back to the stills in the same send, never a second post."""
        # the platform's own mix (desk.platform_wants_video): after a video, something else, unless the day is short
        v = video_for(post, self.name) if desk.platform_wants_video(self.name) else None
        if not v:
            return {"format": "photo", **self.post_stills(post)}
        try:
            return {**self.post_video(post, v), "video": True, "format": "video"}
        except VideoFailed as e:
            got = self.post_stills(post)
            got["video_error"] = self._scrub(str(e))[:300]
            return got


# Threads
# Docs read 2026-11-26: developers.facebook.com/docs/threads/posts (container + threads_publish, text 500
# characters by UTF-8 bytes, JPEG/PNG up to 8 MB, topic_tag, is_made_with_ai), .../retrieve-and-manage-replies/
# create-replies (TEXT container with reply_to_id, then threads_publish; needs threads_manage_replies),
# developers.facebook.com/docs/threads/troubleshooting (container status),
# developers.facebook.com/docs/threads/threads-media (permalink field; token as access_token parameter).

class Threads(Client):
    name = "threads"
    secrets = ("THREADS_TOKEN", "THREADS_USER_ID")
    host = os.environ.get("THREADS_API_HOST", "https://graph.threads.com/v1.0")

    def call(self, method, path, params):
        return self.form(method, f"{self.host}/{path}", {**params, "access_token": self.env["THREADS_TOKEN"]},
                         f"threads {method} {path.split('/')[-1]}")

    def wait(self, container, tries=6, pause=30):
        # the docs advise polling once a minute for five minutes at most; images finish sooner
        for _ in range(tries):
            got = self.call("GET", container, {"fields": "status,error_message"})
            if got.get("status") in ("FINISHED", "PUBLISHED"):
                return
            if got.get("status") in ("ERROR", "EXPIRED"):
                raise PlatformError(f"threads container {container}: {got.get('status')} {got.get('error_message', '')}")
            self.sleep(pause)
        raise PlatformError(f"threads container {container}: not ready after {tries * pause}s")

    def publish(self, container, pause=30):
        # a container can read FINISHED a moment before threads_publish can see it: the call then fails with
        # subcode 4279009 ("media cannot be found") and nothing is posted (seen 2026-11-27 06:10), so one late try is safe
        uid = self.env["THREADS_USER_ID"]
        try:
            return self.call("POST", f"{uid}/threads_publish", {"creation_id": container})["id"]
        except PlatformError as e:
            if "4279009" not in str(e):
                raise
            self.sleep(pause)
            return self.call("POST", f"{uid}/threads_publish", {"creation_id": container})["id"]

    def find(self, post):
        """This story already on the profile: a post whose first line is the headline as threads_text writes it,
        not older than the queue entry. Run before every send, so a lost status commit never means a second post."""
        head = threads_text(post).split("\n", 1)[0]
        born = desk._stamp(post.get("created", ""))
        got = self.call("GET", f"{self.env['THREADS_USER_ID']}/threads", {"fields": "id,text,permalink,timestamp", "limit": 25})
        for t in got.get("data", []):
            seen = desk._stamp(t.get("timestamp", ""))
            if born and seen and seen < born - timedelta(minutes=5):
                continue
            if _same_line((t.get("text") or "").split("\n", 1)[0], head):
                return {"id": t["id"], "url": t.get("permalink", "")}
        return None

    def check(self):
        """Reads the profile the token belongs to and posts nothing."""
        me = self.call("GET", self.env["THREADS_USER_ID"], {"fields": "id,username"})
        return f"token reaches @{me.get('username')}"

    def post_stills(self, post):
        uid = self.env["THREADS_USER_ID"]
        # text first, one image only: the card. No is_made_with_ai label: it marks the media as AI-made, and the
        # photos are real. Every post carries its card (audit 2026-12-02: the alternating text-only post, 2 of 5 a
        # day, was the half that reached no one; Threads shows an image beside the text).
        text_only = desk.photo_less_text(post)
        params = ({"media_type": "TEXT", "text": threads_text(post, photo=False)} if text_only else
                  {"media_type": "IMAGE", "image_url": _images(post)[0], "text": threads_text(post)})
        if threads_tag(post):
            params["topic_tag"] = threads_tag(post)
        container = self.call("POST", f"{uid}/threads", params)["id"]
        self.wait(container)
        return {**self._published(post, self.publish(container)), "format": "text" if text_only else "photo"}

    def post_video(self, post, v, text=None, made_with_ai=False):
        """A VIDEO container with video_url (docs read 2026-11-27: developers.facebook.com/docs/threads/posts; video
        spec: MP4, no edit lists, moov first, H.264 closed GOP 4:2:0, AAC 48 kHz, 23-60 fps, up to 1920 columns,
        5 minutes, 1 GB; ours is the Instagram-spec file). A refused or failed container publishes nothing.
        text: a caption written elsewhere (scripts/short_crosspost.py), which gets no story tag and no Sources reply.
        made_with_ai: is_made_with_ai, Threads' "AI info" label, set on the container (developers.facebook.com/docs/threads/posts,
        "Label AI-generated content", read 2026-12-29)."""
        uid = self.env["THREADS_USER_ID"]
        params = {"media_type": "VIDEO", "video_url": v["url"], "text": text or threads_text(post)}
        if not text and threads_tag(post):
            params["topic_tag"] = threads_tag(post)
        if made_with_ai:
            params["is_made_with_ai"] = "true"
        try:
            container = self.call("POST", f"{uid}/threads", params)["id"]
            self.wait(container, tries=10)  # video processing takes longer than an image
        except PlatformError as e:
            raise VideoFailed(f"threads video: {e}") from None
        media = self.publish(container)
        return {"id": media, "url": self._permalink(media)} if text else self._published(post, media)

    def _permalink(self, media):
        try:
            return self.call("GET", media, {"fields": "permalink"}).get("permalink", "")
        except PlatformError:
            return ""  # the post is live; losing its id here would make the desk post it again

    def _published(self, post, media):
        got = {"id": media, "url": self._permalink(media)}
        # the reply never undoes the post: its outcome is stored beside it. A refused reply (4xx: nothing went out)
        # is tried once more as plain text with no address (E056, 2026-11-30); any other failure may have posted, so
        # it is not retried
        try:
            got["reply"] = self.reply(media, threads_reply_text(post))
        except Exception as e:  # noqa: BLE001
            got["reply_error"] = self._scrub(str(e))[:300]
            if refused(e):
                try:
                    got["reply"] = self.reply(media, threads_plain_reply_text(post))
                    got["reply_plain"] = True
                except Exception as e2:  # noqa: BLE001
                    got["reply_error"] += " | plain: " + self._scrub(str(e2))[:200]
        return got

    def own_sources_reply(self, media_id):
        """The Sources reply this account already has under its post, as {"id": ...}, or None (GET /{media-id}/replies, needs
        threads_read_replies). A refused or unclear reply may have been published (Meta's "Fatal" -1), so a late retry looks
        before it sends: two Sources lines under one post would be a visible error. Raises PlatformError when the
        replies cannot be read; the caller then does not send."""
        me = self.call("GET", self.env["THREADS_USER_ID"], {"fields": "username"}).get("username", "")
        got = self.call("GET", f"{media_id}/replies", {"fields": "id,text,username", "reverse": "true"})
        for r in got.get("data", []):
            # "Sources" covers the linked line "Sources: <url>" and the plain "Sources are named and linked on <domain>" one
            if r.get("username") == me and (r.get("text") or "").startswith("Sources"):
                return {"id": r["id"]}
        return None

    def reply(self, to_id, text):
        """A reply is a TEXT container with reply_to_id, published like any post (needs threads_manage_replies)."""
        uid = self.env["THREADS_USER_ID"]
        container = self.call("POST", f"{uid}/threads", {"media_type": "TEXT", "text": text, "reply_to_id": to_id})["id"]
        self.wait(container)
        return {"id": self.publish(container)}


# Facebook Page
# Docs read 2026-11-26: developers.facebook.com/docs/graph-api/reference/page/photos/ (POST /{page-id}/photos with
# url and published=false, then POST /{page-id}/feed with message and attached_media[n]={"media_fbid": id};
# Page access token, permissions pages_manage_posts, pages_read_engagement, pages_show_list).

class Facebook(Client):
    name = "facebook"
    secrets = ("FB_PAGE_TOKEN", "FB_PAGE_ID")
    video_host = os.environ.get("FB_VIDEO_HOST", "https://graph-video.facebook.com")
    host = os.environ.get("FB_API_HOST", "https://graph.facebook.com")
    version = os.environ.get("FB_API_VERSION", "v27.0")

    _page_token = None

    def page_token(self):
        """The BoardRead Page's own token, never a person's.

        The stored token may be the Page token itself or a user token that manages the Page; with a user token
        the Page token is read from /me/accounts (a Page token got through a long-lived user token does not
        expire: developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived). Posting
        with a user token would put the news on someone's personal profile, so that is refused."""
        if self._page_token is not None:
            return self._page_token
        base, tok = f"{self.host}/{self.version}", self.env["FB_PAGE_TOKEN"]
        try:
            pages = self.form("GET", f"{base}/me/accounts", {"fields": "id,name,access_token", "access_token": tok},
                              "facebook GET accounts").get("data", [])
        except PlatformError:
            pages = None  # a Page token has no /me/accounts
        want = self.env["FB_PAGE_ID"].strip()
        if pages is not None:
            pick = [p for p in pages if p.get("id") == want] or [p for p in pages if "boardread" in p.get("name", "").lower()]
            if len(pick) != 1 or not pick[0].get("access_token"):
                raise PlatformError(f"facebook: the token manages {len(pages)} Page(s) and none is clearly BoardRead")
            self._page_token, self.page_name = pick[0]["access_token"], pick[0].get("name", "")
            self.env["FB_PAGE_ID"] = str(pick[0]["id"])
        else:
            me = self.form("GET", f"{base}/me", {"fields": "id,name,category", "access_token": tok}, "facebook GET me")
            if not me.get("category"):
                raise PlatformError("facebook: the stored token is neither a Page token nor a user token that manages a Page")
            self._page_token, self.page_name = tok, me.get("name", "")
            self.env["FB_PAGE_ID"] = str(me["id"])
        self.env["_page_token"] = self._page_token  # scrubbed from this client's errors like the stored secrets
        redact.register(self._page_token)  # and from every saved file and log line of the run
        return self._page_token

    def page_id(self):
        """The Page's id as page_token() resolved it from the token. The stored FB_PAGE_ID may be a placeholder: read
        before the token was resolved it sent "BURAYA_ID" to the Graph API, and every duplicate check failed
        (2026-11-27, six failed checks a post, then skipped)."""
        self.page_token()
        return self.env["FB_PAGE_ID"]

    def call(self, path, params):
        return self.form("POST", f"{self.host}/{self.version}/{path}", {**params, "access_token": self.page_token()},
                         f"facebook POST {path.split('/')[-1]}")

    def message(self, post_id):
        """The text of one of the Page's own posts as it stands (pages_read_engagement, which find() already uses)."""
        got = self.form("GET", f"{self.host}/{self.version}/{post_id}", {"fields": "message", "access_token": self.page_token()},
                        "facebook GET message")
        return got.get("message") or ""

    def edit(self, post_id, message):
        """New text for a post this app made: POST /{page-post-id} with message, under pages_manage_posts, the right that
        publishes (developers.facebook.com/docs/pages-api/posts, "An app can only update a Page post if the post was made
        using that app"; /docs/permissions, pages_manage_posts: "Update a post, photo, or video on your Page"; read
        29 Dec 2026). A comment needs pages_manage_engagement, which the token does not hold."""
        got = self.call(post_id, {"message": message})
        if not got.get("success"):
            raise PlatformError(f"facebook: the edit was not confirmed: {str(got)[:200]}")

    def check(self):
        """Reads the Page and posts nothing."""
        self.page_token()
        return f"page {self.page_name!r} reachable" + (" (stored token is the Page token)" if self._page_token == self.env["FB_PAGE_TOKEN"] else " (Page token read through the user token)")

    def find(self, post):
        """This story already on the Page: a post whose text carries the story's own page address."""
        page, url = self.page_id(), story_page(post)
        got = self.form("GET", f"{self.host}/{self.version}/{page}/posts",
                        {"fields": "id,message,permalink_url,created_time", "limit": 25, "access_token": self.page_token()},
                        "facebook GET posts")
        for m in got.get("data", []):
            if url in (m.get("message") or ""):
                return {"id": m["id"], "url": m.get("permalink_url") or f"https://www.facebook.com/{m['id']}"}
        return None

    def token_expiry(self):
        """When the stored token stops working, from Meta's debug_token (a token may inspect itself): 
        expires_at and data_access_expires_at, as {"expires", "data_access"} datetimes (None: no end reported). Posts nothing."""
        tok = self.env["FB_PAGE_TOKEN"]
        got = self.form("GET", f"{self.host}/{self.version}/debug_token", {"input_token": tok, "access_token": tok},
                        "facebook GET debug_token").get("data", {})
        # expires_at 0 means the token itself never expires; data_access_expires_at is the separate 90-day window
        # after which Meta stops returning user data until someone re-authorises the app. Both are reported, apart.
        at = lambda k: datetime.fromtimestamp(got[k], timezone.utc) if got.get(k) else None  # noqa: E731
        return {"expires": at("expires_at"), "data_access": at("data_access_expires_at")}

    def post_video(self, post, v):
        """A Page video from a public URL: POST graph-video.facebook.com/{page-id}/videos with file_url and
        description (docs read 2026-11-27: developers.facebook.com/docs/graph-api/reference/page/videos/, file_url
        "Accessible URL of a video file", published defaults to true; Page token with pages_manage_posts). The text
        is the link post's message, so the story address is in it and find() still sees the post."""
        self.page_token()
        page = self.page_id()
        try:
            got = self.form("POST", f"{self.video_host}/{self.version}/{page}/videos",
                            {"file_url": v["url"], "description": facebook_text(post), "title": _head(post)[:255],
                             "access_token": self.page_token()}, "facebook POST videos")
        except PlatformError as e:
            if refused(e):
                raise VideoFailed(str(e)) from None
            raise
        vid = got["id"]
        return {"id": vid, "url": f"https://www.facebook.com/{page}/videos/{vid}"}

    def post_stills(self, post):
        """A link post or a photo post, in turn. Link post: POST /{page-id}/feed with message and link; Facebook builds
        the preview from the page's Open Graph tags (developers.facebook.com/docs/pages-api/posts), so the message
        leaves the headline to the preview. Photo post: POST /{page-id}/photos with url and caption
        (developers.facebook.com/docs/graph-api/reference/page/photos/), the card with the headline and the address
        in the text. At most one link post a day (E102, logged by log_link_experiment): Meta has been testing a monthly cap on them for Pages
        since December 2025 (TechCrunch 2025-12-17; publisher Pages excluded then)."""
        self.page_token()
        page = self.page_id()
        if "link" in desk.platform_formats("facebook"):  # E102: at most one link post a day, the rest are photos
            alts = desk.alt_texts(post) or []
            got = self.call(f"{page}/photos", {"url": _images(post)[0], "caption": facebook_text(post),
                                               **({"alt_text_custom": alts[0]} if alts else {})})
            pid = got.get("post_id") or got["id"]
            return {"id": pid, "url": f"https://www.facebook.com/{pid}", "format": "photo"}
        pid = self.call(f"{page}/feed", {"message": facebook_link_text(post), "link": story_page(post, "facebook")})["id"]
        log_link_experiment(post, pid)
        return {"id": pid, "url": f"https://www.facebook.com/{pid}", "format": "link"}

    def last_story_at(self):
        """When the Page's newest story went up (GET /{page-id}/stories, creation_time, same docs), or None. The
        Page is the record: two publish runs started from one commit sent the same frame twice on 2026-11-27."""
        self.page_token()
        got = self.form("GET", f"{self.host}/{self.version}/{self.page_id()}/stories",
                        {"fields": "creation_time,status", "limit": 5, "access_token": self.page_token()}, "facebook GET stories")
        stamps = [int(x["creation_time"]) for x in got.get("data", []) if str(x.get("creation_time", "")).isdigit()]
        return datetime.fromtimestamp(max(stamps), timezone.utc) if stamps else None

    def post_story(self, image_url, alt=""):
        """A photo story on the Page (docs read 2026-11-27: developers.facebook.com/docs/page-stories-api/). The photo
        is uploaded unpublished with POST /{page-id}/photos (url, published=false), then POST /{page-id}/photo_stories
        with photo_id makes it the story. Same Page token and pages_manage_posts as a feed post. A story takes no
        caption, sticker or link through this API, and a photo already used in a published post cannot be reused."""
        self.page_token()  # resolves FB_PAGE_ID to the Page the token manages
        page = self.page_id()
        # alt_text_custom: "accessible alternative description for an image" (Graph API photo reference, read 2026-11-28)
        photo = self.call(f"{page}/photos", {"url": image_url, "published": "false",
                                              **({"alt_text_custom": alt[:1000]} if alt else {})})["id"]
        got = self.call(f"{page}/photo_stories", {"photo_id": photo})
        if not got.get("success") or not got.get("post_id"):
            raise PlatformError(f"facebook: photo_stories did not confirm the story: {str(got)[:200]}")
        pid = str(got["post_id"])
        return {"id": pid, "url": f"https://www.facebook.com/{pid}", "photo_id": photo}


# Bluesky
# Docs read 2026-11-26: docs.bsky.app/docs/advanced-guides/posts and docs.bsky.app/docs/tutorials/creating-a-post
# (app.bsky.feed.post, app.bsky.embed.external with uri, title, description and an optional thumb blob, uploadBlob),
# atproto lexicon com.atproto.server.createSession (identifier + app password -> accessJwt, did).
# The two pages disagree on the per-image cap (1,000,000 bytes and 2 MB); the stricter one is used for the thumb.

class Bluesky(Client):
    name = "bluesky"
    secrets = ("BSKY_HANDLE", "BSKY_APP_PASSWORD")
    VIDEO = os.environ.get("BSKY_VIDEO", "https://video.bsky.app")
    host = os.environ.get("BSKY_PDS", "https://bsky.social")
    MAX_BYTES = 1_000_000
    # app.bsky.embed.video "maxSize", bluesky-social/atproto lexicons/app/bsky/embed/video.json, read 2026-12-28; ours are under 20 MB
    MAX_VIDEO_BYTES = 300_000_000

    def xrpc(self, name, body, jwt=None, raw=None, mime=None):
        headers = {"Authorization": f"Bearer {jwt}"} if jwt else {}
        if raw is not None:
            req = urllib.request.Request(f"{self.host}/xrpc/{name}", data=raw, method="POST",
                                         headers={**headers, "Content-Type": mime})
            return json.loads(self._open(req, f"bluesky {name}"))
        return self.json(f"{self.host}/xrpc/{name}", body, f"bluesky {name}", headers)

    def check(self):
        """Logs in and posts nothing: proves the handle and app password before the platform is switched on."""
        sess = self.xrpc("com.atproto.server.createSession",
                         {"identifier": self.env["BSKY_HANDLE"], "password": self.env["BSKY_APP_PASSWORD"]})
        return f"logged in as @{sess.get('handle')}"

    def ensure_bot_label(self):
        """The account's own "bot" self-label on its profile record (atproto.com/guides/bot-tutorial, read 2026-11-27):
        Bluesky's disclosure for automated accounts, in place of a line in every post. The profile is read first and
        written back whole, with swapRecord, so the name, bio and avatar stay and a concurrent edit is never lost.
        Returns "set" or "already"."""
        sess = self.xrpc("com.atproto.server.createSession",
                         {"identifier": self.env["BSKY_HANDLE"], "password": self.env["BSKY_APP_PASSWORD"]})
        jwt, did = sess["accessJwt"], sess["did"]
        req = urllib.request.Request(f"{self.host}/xrpc/com.atproto.repo.getRecord?" + urllib.parse.urlencode(
            {"repo": did, "collection": "app.bsky.actor.profile", "rkey": "self"}), headers={"Authorization": f"Bearer {jwt}"})
        got = json.loads(self._open(req, "bluesky getRecord"))
        record = got.get("value") or {"$type": "app.bsky.actor.profile"}
        labels = record.get("labels") or {"$type": "com.atproto.label.defs#selfLabels", "values": []}
        if any(v.get("val") == "bot" for v in labels.get("values", [])):
            return "already"
        labels["values"] = list(labels.get("values", [])) + [{"val": "bot"}]
        record["labels"] = labels
        body = {"repo": did, "collection": "app.bsky.actor.profile", "rkey": "self", "record": record}
        if got.get("cid"):
            body["swapRecord"] = got["cid"]
        self.xrpc("com.atproto.repo.putRecord", body, jwt=jwt)
        return "set"

    def pin(self, text):
        """E079: one post, its links made clickable, then pinned: the profile record's pinnedPost is a strongRef to it
        (atproto lexicon app.bsky.actor.profile, read through DeepWiki 2026-11-30). The profile is written back whole
        with swapRecord, as in ensure_bot_label. Returns {"uri", "cid"}."""
        sess = self.xrpc("com.atproto.server.createSession",
                         {"identifier": self.env["BSKY_HANDLE"], "password": self.env["BSKY_APP_PASSWORD"]})
        jwt, did = sess["accessJwt"], sess["did"]
        facets = []
        for m in re.finditer(r"(?:https?://)?[a-z0-9.-]+\.[a-z]{2,}/[^\s]*", text):
            start = len(text[:m.start()].encode("utf-8"))
            uri = m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)
            facets.append({"index": {"byteStart": start, "byteEnd": start + len(m.group(0).encode("utf-8"))},
                           "features": [{"$type": "app.bsky.richtext.facet#link", "uri": uri}]})
        record = {"$type": "app.bsky.feed.post", "text": text, "facets": facets, "langs": ["en"],
                  "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
        post = self.xrpc("com.atproto.repo.createRecord", {"repo": did, "collection": "app.bsky.feed.post", "record": record}, jwt=jwt)
        req = urllib.request.Request(f"{self.host}/xrpc/com.atproto.repo.getRecord?" + urllib.parse.urlencode(
            {"repo": did, "collection": "app.bsky.actor.profile", "rkey": "self"}), headers={"Authorization": f"Bearer {jwt}"})
        got = json.loads(self._open(req, "bluesky getRecord"))
        profile = got.get("value") or {"$type": "app.bsky.actor.profile"}
        profile["pinnedPost"] = {"uri": post["uri"], "cid": post["cid"]}
        body = {"repo": did, "collection": "app.bsky.actor.profile", "rkey": "self", "record": profile}
        if got.get("cid"):
            body["swapRecord"] = got["cid"]
        self.xrpc("com.atproto.repo.putRecord", body, jwt=jwt)
        return {"uri": post["uri"], "cid": post["cid"]}

    APPVIEW = os.environ.get("BSKY_APPVIEW", "https://public.api.bsky.app")

    def find(self, post):
        """This story already on the profile: a recent post whose link card points at the story page. The public
        AppView answers without logging in, so the check costs no session."""
        url = story_page(post)
        got = self.form("GET", f"{self.APPVIEW}/xrpc/app.bsky.feed.getAuthorFeed",
                        {"actor": self.env["BSKY_HANDLE"], "limit": 30, "filter": "posts_no_replies"}, "bluesky getAuthorFeed")
        for item in got.get("feed", []):
            p = item.get("post") or {}
            rec = p.get("record") or {}
            ext = (rec.get("embed") or {}).get("external") or {}
            # a video post has no link card: its story address is a link facet in the text
            links = [f.get("uri", "") for fc in rec.get("facets") or [] for f in fc.get("features") or []]
            if ext.get("uri") == url or any(u.split("?")[0] == url for u in links):
                rkey = p.get("uri", "").rsplit("/", 1)[-1]
                return {"id": p.get("uri", ""), "url": f"https://bsky.app/profile/{self.env['BSKY_HANDLE']}/post/{rkey}"}
        return None

    def post_video(self, post, v, text=None, facets=()):
        """app.bsky.embed.video through the video service, the method the docs recommend so the post never shows
        before its video is ready (docs read 2026-11-27: docs.bsky.app/docs/tutorials/video: a service token from
        com.atproto.server.getServiceAuth, audience the PDS's did:web, lxm com.atproto.repo.uploadBlob, 30 minutes;
        POST video.bsky.app app.bsky.video.uploadVideo; poll app.bsky.video.getJobStatus for the blob; lexicon
        app.bsky.embed.video: video/mp4 up to 300 MB, with alt and aspectRatio). Bluesky-hosted accounts need a
        verified email and have a daily video allowance; a refusal anywhere before createRecord posts nothing."""
        sess = self.xrpc("com.atproto.server.createSession",
                         {"identifier": self.env["BSKY_HANDLE"], "password": self.env["BSKY_APP_PASSWORD"]})
        jwt, did = sess["accessJwt"], sess["did"]
        try:
            pds = next(s["serviceEndpoint"] for s in (sess.get("didDoc") or {}).get("service", [])
                       if s.get("id", "").endswith("#atproto_pds"))
            aud = "did:web:" + urllib.parse.urlparse(pds).hostname
            exp = int(time.time()) + 1800
            tok = self._service_auth(jwt, aud, exp)
            # the bytes come from the media commit itself: jsDelivr, which the URL names for Meta, answered 403 over its own
            # 20 MB a file and 50 MB a package, and four videos went out as cards (2026-11-28 to 12-21)
            data = self.fetch(re.sub(r"^https://cdn\.jsdelivr\.net/gh/([^@]+)@([^/]+)/", r"https://raw.githubusercontent.com/\1/\2/", v["url"]))
            if len(data) > self.MAX_VIDEO_BYTES:
                raise PlatformError(f"{len(data)} bytes, over the {self.MAX_VIDEO_BYTES} limit")
            q = urllib.parse.urlencode({"did": did, "name": f"{post['id']}.mp4"})
            req = urllib.request.Request(f"{self.VIDEO}/xrpc/app.bsky.video.uploadVideo?{q}", data=data, method="POST",
                                         headers={"Authorization": f"Bearer {tok}", "Content-Type": "video/mp4"})
            job = json.loads(self._open(req, "bluesky uploadVideo"))
            job = job.get("jobStatus", job)
            blob = job.get("blob")
            for _ in range(90):
                if blob:
                    break
                if job.get("state") == "JOB_STATE_FAILED":
                    raise PlatformError(f"bluesky video job failed: {job.get('error') or job.get('message', '')}")
                self.sleep(2)
                job = self.form("GET", f"{self.VIDEO}/xrpc/app.bsky.video.getJobStatus", {"jobId": job["jobId"]},
                                "bluesky getJobStatus").get("jobStatus", {})
                blob = job.get("blob")
            if not blob:
                raise PlatformError("bluesky video not processed after 3 minutes")
        except (PlatformError, KeyError, StopIteration, TypeError) as e:
            raise VideoFailed(f"bluesky video: {e}") from None
        text, facets = (text, list(facets)) if text else bluesky_video_text(post)
        record = {"$type": "app.bsky.feed.post", "text": text, "facets": facets, "langs": ["en"],
                  "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                  "embed": {"$type": "app.bsky.embed.video", "video": blob, "alt": _head(post),
                            "aspectRatio": {"width": 1080, "height": v["height"]}}}
        got = self.xrpc("com.atproto.repo.createRecord",
                        {"repo": did, "collection": "app.bsky.feed.post", "record": record}, jwt)
        rkey = got["uri"].rsplit("/", 1)[-1]
        return {"id": got["uri"], "url": f"https://bsky.app/profile/{self.env['BSKY_HANDLE']}/post/{rkey}"}

    def _service_auth(self, jwt, aud, exp):
        q = urllib.parse.urlencode({"aud": aud, "lxm": "com.atproto.repo.uploadBlob", "exp": exp})
        req = urllib.request.Request(f"{self.host}/xrpc/com.atproto.server.getServiceAuth?{q}",
                                     headers={"Authorization": f"Bearer {jwt}"})
        tok = json.loads(self._open(req, "bluesky getServiceAuth"))["token"]
        self.env["_service_token"] = tok  # scrubbed from this client's errors
        return tok

    def post_stills(self, post):
        sess = self.xrpc("com.atproto.server.createSession",
                         {"identifier": self.env["BSKY_HANDLE"], "password": self.env["BSKY_APP_PASSWORD"]})
        jwt, did = sess["accessJwt"], sess["did"]
        if desk.bluesky_link_cards_full():
            return self.post_image(post, jwt, did)
        card = {"uri": story_page(post, "bluesky"), "title": _head(post), "description": bluesky_description(post)}
        # Bluesky crops a link-card thumb to about 1.91:1, which cut the 4:5 card through its headline. The article's
        # own 1200x630 share image (the og:image every other link preview shows) fits; until the site has built it,
        # the card is the fallback.
        # a card with no photo goes as a link card without a thumbnail: no type-only image (Kerem, 2026-11-29)
        data = b""
        if not desk.photo_less_text(post):
            try:
                data = self.fetch(f"{desk.CONFIG['site_url']}/og/{post['id']}.jpg")
            except PlatformError:
                data = self.fetch(_images(post)[0])
        # a link card without a thumbnail still works, so an oversize card is skipped rather than failing the post
        if data and len(data) <= self.MAX_BYTES:
            card["thumb"] = self.xrpc("com.atproto.repo.uploadBlob", None, jwt, raw=data, mime="image/jpeg")["blob"]
        text, facets = bluesky_text(post)
        record = {"$type": "app.bsky.feed.post", "text": text, "langs": ["en"],
                  "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                  "embed": {"$type": "app.bsky.embed.external", "external": card}}
        if facets:
            record["facets"] = facets
        got = self.xrpc("com.atproto.repo.createRecord",
                        {"repo": did, "collection": "app.bsky.feed.post", "record": record}, jwt)
        # the web URL of an at:// URI is bsky.app/profile/<handle>/post/<rkey>
        rkey = got["uri"].rsplit("/", 1)[-1]
        return {"id": got["uri"], "url": f"https://bsky.app/profile/{self.env['BSKY_HANDLE']}/post/{rkey}", "format": "link"}

    def post_image(self, post, jwt, did):
        """The image as the post, the story address as a link facet in the text (E085, 2026-11-30: at most
        bluesky_link_cards_daily_max link cards a day). The article's 1200x630 share image, else the first card;
        alt text is the photo's own. desk keeps a post with no photo off Bluesky once the link cards are used up."""
        og = True
        try:
            data, ratio = self.fetch(f"{desk.CONFIG['site_url']}/og/{post['id']}.jpg"), {"width": 1200, "height": 630}
        except PlatformError:
            data, ratio, og = self.fetch(_images(post)[0]), {"width": 1080, "height": 1350}, False
        if len(data) > self.MAX_BYTES:
            raise PlatformError("bluesky image over the blob limit")
        blob = self.xrpc("com.atproto.repo.uploadBlob", None, jwt, raw=data, mime="image/jpeg")["blob"]
        # the alt rule judges the share card; the first card is another image, so its alt is the headline alone
        alt = _image_alt(post) if og else _head(post)  # stored on the slot: a Bluesky alt cannot be edited, so the record is the only proof of what it says
        text, facets = bluesky_video_text(post)
        record = {"$type": "app.bsky.feed.post", "text": text, "facets": facets, "langs": ["en"],
                  "createdAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                  "embed": {"$type": "app.bsky.embed.images", "images": [
                      {"image": blob, "alt": alt, "aspectRatio": ratio}]}}
        got = self.xrpc("com.atproto.repo.createRecord",
                        {"repo": did, "collection": "app.bsky.feed.post", "record": record}, jwt)
        rkey = got["uri"].rsplit("/", 1)[-1]
        return {"id": got["uri"], "url": f"https://bsky.app/profile/{self.env['BSKY_HANDLE']}/post/{rkey}", "format": "image", "alt": alt}


def preview_arm(post):
    """E096 test arm, fixed per post so a retry lands in the same arm: True shows the link preview."""
    return zlib.crc32(post.get("id", "").encode()) % 2 == 1


# Telegram channel
# Docs read 2026-11-26: core.telegram.org/bots/api (sendPhoto, sendMediaGroup with 2-10 InputMediaPhoto, sendMessage, disable_notification,
# link_preview_options (disable_web_page_preview is no longer listed; both are sent),
# caption 0-1024 characters, photo by HTTP URL up to 5 MB per "Sending files", ResponseParameters.retry_after).
# The bot must be an administrator of the channel with permission to post.

class Telegram(Client):
    name = "telegram"
    secrets = ("TG_BOT_TOKEN", "TG_CHANNEL")
    host = os.environ.get("TG_API_HOST", "https://api.telegram.org")

    def call(self, method, params):
        got = self.json(f"{self.host}/bot{self.env['TG_BOT_TOKEN']}/{method}", params, f"telegram {method}")
        if not got.get("ok"):
            raise PlatformError(self._scrub(f"telegram {method}: {json.dumps(got)[:300]}"))
        return got["result"]

    def upload(self, method, params, field, data, filename="card.jpg"):
        """The same call with one file sent as multipart/form-data ("Sending files": upload, up to 10 MB for photos)."""
        return self.upload_group(method, params, {field: (filename, data)})

    def upload_group(self, method, params, files):
        """The same call with several files sent as multipart/form-data, `files` {field: (filename, bytes)}. A sendMediaGroup
        item then names its file as "attach://<field>". Telegram's own server fetching a picture by URL failed on the third
        image of the games album (WEBPAGE_CURL_FAILED, 8 Dec 2026), so what the desk already holds goes up as bytes."""
        import uuid
        edge = uuid.uuid4().hex
        parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'
                 f'{json.dumps(v) if isinstance(v, (dict, list, bool)) else v}\r\n'.encode() for k, v in params.items()]
        for field, (filename, data) in files.items():
            parts.append(f'--{edge}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                         f'Content-Type: image/jpeg\r\n\r\n'.encode() + data + b"\r\n")
        req = urllib.request.Request(f"{self.host}/bot{self.env['TG_BOT_TOKEN']}/{method}",
                                     data=b"".join(parts) + f"--{edge}--\r\n".encode(), method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={edge}"})
        got = json.loads(self._open(req, f"telegram {method}"))
        if not got.get("ok"):
            raise PlatformError(self._scrub(f"telegram {method}: {json.dumps(got)[:300]}"))
        return got["result"]

    PUBLIC = os.environ.get("TG_PUBLIC_HOST", "https://t.me")

    def find(self, post):
        """This story already in the channel. The Bot API cannot read a channel's history, but a public channel's
        web preview (t.me/s/<name>) lists its recent posts without a login: a post that links the story page, or
        whose first line is the headline, and is not older than the queue entry, is this story. Run before every
        send, like the other platforms: a send whose status commit was lost posted the same story twice on
        2026-11-26 (t.me/boardread/23 and /25)."""
        import html as html_
        chat = self.env["TG_CHANNEL"]
        # the secret may hold the numeric chat id: the channel's public name comes from getChat then
        name = chat.lstrip("@") if chat.startswith("@") else (self.call("getChat", {"chat_id": chat}).get("username") or "")
        if not name:
            raise PlatformError("telegram: a private channel cannot be checked for an earlier send")
        page = self._open(urllib.request.Request(f"{self.PUBLIC}/s/{name}", headers={"User-Agent": "Mozilla/5.0"}),
                          "telegram channel page").decode("utf-8", "replace")
        url, head = story_page(post), _head(post)
        born = desk._stamp(post.get("created", ""))
        for block in page.split('data-post="')[1:]:
            mid = block.split('"', 1)[0].rsplit("/", 1)[-1]
            when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
            seen = desk._stamp(when.group(1)) if when else None
            if born and seen and seen < born - timedelta(minutes=5):
                continue
            text = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.S)
            first = html_.unescape(re.sub(r"<br\s*/?>", "\n", text.group(1)) if text else "")
            first = re.sub(r"<[^>]+>", "", first).strip().split("\n", 1)[0]
            if url in block or _same_line(first, head) or _same_line(first, _with_ticker(post, head, 300)):
                return {"id": mid, "url": f"https://t.me/{name}/{mid}"}
        return None

    def find_digest(self, since):
        """Today's evening digest already in the channel (its first line is the digest title), or None. Read from the
        public web preview, like find(): two runs that both read the state before either recorded a send each posted
        the digest on 2026-11-27 (t.me/boardread/36 and /37)."""
        import html as html_
        chat = self.env["TG_CHANNEL"]
        name = chat.lstrip("@") if chat.startswith("@") else (self.call("getChat", {"chat_id": chat}).get("username") or "")
        if not name:
            raise PlatformError("telegram: a private channel cannot be checked for an earlier digest")
        page = self._open(urllib.request.Request(f"{self.PUBLIC}/s/{name}", headers={"User-Agent": "Mozilla/5.0"}),
                          "telegram channel page").decode("utf-8", "replace")
        title = re.sub(r"<[^>]+>", "", digest_text([]).split("\n", 1)[0])
        for block in page.split('data-post="')[1:]:
            mid = block.split('"', 1)[0].rsplit("/", 1)[-1]
            when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
            seen = desk._stamp(when.group(1)) if when else None
            text = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.S)
            first = html_.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", text.group(1)) if text else "")).strip()
            if seen and seen >= since and first.split("\n", 1)[0].strip() == title:
                return {"id": mid, "url": f"https://t.me/{name}/{mid}"}
        return None

    def check(self):
        """Reads the bot and the channel and posts nothing; fails if the bot cannot post there."""
        bot = self.call("getMe", {})
        chat = self.call("getChat", {"chat_id": self.env["TG_CHANNEL"]})
        member = self.call("getChatMember", {"chat_id": self.env["TG_CHANNEL"], "user_id": bot["id"]})
        if member.get("status") != "creator" and not member.get("can_post_messages"):
            raise PlatformError(f"telegram: @{bot.get('username')} is not allowed to post in {chat.get('title')}")
        return f"bot @{bot.get('username')} can post in {chat.get('title')} (@{chat.get('username') or 'private'})"

    def post_video(self, post, v, caption=None):
        """sendVideo by HTTP URL (docs read 2026-11-27: core.telegram.org/bots/api#sendvideo, MPEG4, caption 0-1024
        after entities, cover by URL, supports_streaming; "Sending files": by URL up to 20 MB for non-photo files and
        the file must carry the right MIME type, which jsDelivr serves as video/mp4). A refusal sends nothing."""
        chat = self.env["TG_CHANNEL"]
        try:
            first = self.call("sendVideo", {"chat_id": chat, "video": v["url"], "cover": v["cover"],
                                            "caption": caption or telegram_caption(post), "parse_mode": "HTML",
                                            "supports_streaming": True, "width": 1080, "height": v["height"],
                                            "disable_notification": not is_breaking(post)})
        except PlatformError as e:
            if refused(e) or '"ok": false' in str(e):  # an answer that says no; a network error may have sent
                raise VideoFailed(str(e)) from None
            raise
        username = (first.get("chat") or {}).get("username") or (chat.lstrip("@") if chat.startswith("@") else "")
        return {"id": str(first["message_id"]), "url": f"https://t.me/{username}/{first['message_id']}" if username else ""}

    def post_stills(self, post):
        # one photo, as news channels post: the detail slides repeat what the caption already says
        urls = _images(post)[:1]
        chat, caption = self.env["TG_CHANNEL"], telegram_caption(post)
        # routine posts are silent; only a breaking story (score at the desk's breaking bar) notifies subscribers
        silent = {"disable_notification": not is_breaking(post)}
        arm = None
        if desk.photo_less_text(post):
            # a card with no photo goes as text with its link, no preview image (Kerem, 2026-11-29). E096: with
            # desk.json growth.tg_preview_test on, half the text posts (fixed by the post id) show the article's own
            # og:image as a large link preview instead, and the post records which arm it was in, for the views comparison
            arm = preview_arm(post) if desk.growth("tg_preview_test") else None
            opts = ({"is_disabled": False, "url": story_page(post, "telegram"), "prefer_large_media": True} if arm
                    else {"is_disabled": True})
            first = self.call("sendMessage", {"chat_id": chat, "text": caption, "parse_mode": "HTML", **silent,
                                              "link_preview_options": opts, "disable_web_page_preview": not arm})
        elif len(urls) == 1:
            params = {"chat_id": chat, "caption": caption, "parse_mode": "HTML", **silent}
            try:
                first = self.call("sendPhoto", {**params, "photo": urls[0]})
            except PlatformError as e:
                # Telegram's own fetch of the URL can fail while the file is served (2026-11-30 21:00, 1830-1:
                # "failed to get HTTP URL content", the same JPEG answered 200 minutes later); the refusal sent
                # nothing, so the bytes go up directly instead
                if "failed to get HTTP URL content" not in str(e) and "wrong file identifier" not in str(e):
                    raise
                first = self.upload("sendPhoto", params, "photo", self.fetch(urls[0]))
                try:  # the audit line of the self-healing log (recover.py); a failed write never undoes the send
                    from . import recover
                    recover.log("telegram-photo-url", "upload the photo as a file", f"sent {post.get('id', '')} as an upload")
                except Exception as le:  # noqa: BLE001
                    print(f"recovery log not written: {str(le)[:120]}")
        else:
            media = [{"type": "photo", "media": u} for u in urls]
            media[0].update(caption=caption, parse_mode="HTML")  # an album shows the caption of its first photo
            first = self.call("sendMediaGroup", {"chat_id": chat, "media": media, **silent})[0]
        username = (first.get("chat") or {}).get("username") or (chat.lstrip("@") if chat.startswith("@") else "")
        got = {"id": str(first["message_id"]), "url": f"https://t.me/{username}/{first['message_id']}" if username else ""}
        return {**got, "preview": arm} if arm is not None else got

    def pin(self, text):
        """Send one silent message and pin it. Channels never notify on a pin (core.telegram.org/bots/api#pinchatmessage);
        the bot needs can_pin_messages, or can_edit_messages in a channel."""
        chat = self.env["TG_CHANNEL"]
        # a pin already in place is edited, not replaced: a second pinned post would sit in the channel feed (1 Dec 2026,
        # the Boardread -> BoardRead rename). getChat returns the channel's current pinned_message.
        cur = (self.call("getChat", {"chat_id": chat}) or {}).get("pinned_message") or {}
        if cur.get("message_id"):
            if cur.get("text") != text:
                self.call("editMessageText", {"chat_id": chat, "message_id": cur["message_id"], "text": text,
                                              "link_preview_options": {"is_disabled": True}})
            return {"id": str(cur["message_id"]), "edited": cur.get("text") != text}
        got = self.call("sendMessage", {"chat_id": chat, "text": text, "disable_notification": True,
                                        "link_preview_options": {"is_disabled": True}, "disable_web_page_preview": True})
        self.call("pinChatMessage", {"chat_id": chat, "message_id": got["message_id"], "disable_notification": True})
        return {"id": str(got["message_id"])}

    def invite_link(self, name):
        """One named invite link to the channel, so the app's Invite Links screen counts the joins that came through it
        (docs read 2026-11-30: core.telegram.org/bots/api#createchatinvitelink, name 0-32 characters; the bot must be an
        admin with the right to invite users). The Bot API returns no join count; the owner reads it in the app."""
        got = self.call("createChatInviteLink", {"chat_id": self.env["TG_CHANNEL"], "name": name[:32]})
        return got["invite_link"]

    def quiz(self, question, options, answer, explanation=""):
        """A native quiz poll (docs read 2026-11-29: core.telegram.org/bots/api#sendpoll, Bot API 10.5: type "quiz",
        question 1-300 characters, 1-12 options, explanation 0-200 characters shown after a wrong answer; channel polls
        are anonymous). 10.5 lists correct_option_ids (a list); the older correct_option_id is sent too, since an
        unknown field is ignored. A silent send: a quiz is never breaking news. Returns {"id", "url"}."""
        chat = self.env["TG_CHANNEL"]
        got = self.call("sendPoll", {"chat_id": chat, "question": question[:300], "type": "quiz", "is_anonymous": True,
                                     "options": [{"text": o[:100]} for o in options], "correct_option_ids": [answer],
                                     "correct_option_id": answer, "explanation": explanation[:200],
                                     "disable_notification": True})
        username = (got.get("chat") or {}).get("username") or (chat.lstrip("@") if chat.startswith("@") else "")
        return {"id": str(got["message_id"]), "url": f"https://t.me/{username}/{got['message_id']}" if username else ""}

    def find_quiz(self, since, question):
        """Today's quiz poll already in the channel, or None. Read from the public web preview like find_digest: a poll
        whose question is `question` and that is not older than `since`. Raises when the page cannot be read: an
        unknown is never a reason to post a second poll."""
        import html as html_
        chat = self.env["TG_CHANNEL"]
        name = chat.lstrip("@") if chat.startswith("@") else (self.call("getChat", {"chat_id": chat}).get("username") or "")
        if not name:
            raise PlatformError("telegram: a private channel cannot be checked for an earlier quiz")
        page = self._open(urllib.request.Request(f"{self.PUBLIC}/s/{name}", headers={"User-Agent": "Mozilla/5.0"}),
                          "telegram channel page").decode("utf-8", "replace")
        if "tgme_" not in page:  # an error page or a redirect is not proof that nothing was sent
            raise PlatformError("telegram: the channel page did not load")
        for block in page.split('data-post="')[1:]:
            mid = block.split('"', 1)[0].rsplit("/", 1)[-1]
            when = re.search(r'<time[^>]*datetime="([^"]+)"', block)
            seen = desk._stamp(when.group(1)) if when else None
            ask = re.search(r'class="tgme_widget_message_poll_question"[^>]*>(.*?)</div>', block, re.S)
            text = html_.unescape(re.sub(r"<[^>]+>", "", ask.group(1))).strip() if ask else ""
            if seen and seen >= since and text == question:
                return {"id": mid, "url": f"https://t.me/{name}/{mid}"}
        return None

    def quiz_reveal(self, quiz_id, text):
        """The answer as a silent reply under the poll (docs read 2026-11-30: core.telegram.org/bots/api#sendmessage,
        reply_parameters with message_id; allow_sending_without_reply sends it even if the poll was deleted)."""
        got = self.call("sendMessage", {"chat_id": self.env["TG_CHANNEL"], "text": text, "parse_mode": "HTML",
                                        "reply_parameters": {"message_id": int(quiz_id), "allow_sending_without_reply": True},
                                        "disable_notification": True, "disable_web_page_preview": True,
                                        "link_preview_options": {"is_disabled": True}})
        return {"id": str(got["message_id"])}

    def quiz_votes(self, quiz_id):
        """Close the poll and return its tally (docs read 2026-11-30: core.telegram.org/bots/api#stoppoll returns the
        stopped Poll; total_voter_count and PollOption.voter_count). The Bot API has no read of a live poll's count, so
        closing it is the one way the bot can log the votes."""
        got = self.call("stopPoll", {"chat_id": self.env["TG_CHANNEL"], "message_id": int(quiz_id)})
        return {"total": got.get("total_voter_count"), "options": [o.get("voter_count") for o in got.get("options", [])]}

    def digest(self, posts):
        """The evening digest: one silent text message, links not expanded."""
        got = self.call("sendMessage", {"chat_id": self.env["TG_CHANNEL"], "text": digest_text(posts), "parse_mode": "HTML",
                                        "disable_notification": True, "disable_web_page_preview": True,
                                        "link_preview_options": {"is_disabled": True}})
        return {"id": str(got["message_id"])}


CLIENTS = {"threads": Threads, "facebook": Facebook, "bluesky": Bluesky, "telegram": Telegram}


# The Sources reply of a Threads post is sent right after the post and its outcome stored beside it (Threads._published).
# A reply that failed there used to stay failed for ever: 2026-11-30-0843-2, 2026-11-27-2331-1 and 2026-11-28-2021-1 have no
# Sources line under them. complete_threads_replies is the later run that finishes them.
REPLY_MAX_TRIES = 5
REPLY_GAP_MINUTES = 30  # between tries on one post: a platform that refused is not asked again at once
REPLY_PER_RUN = 3       # a run never sends more than this many replies, so a backlog cannot trip Threads' rate limits


def threads_reply_due(post, now):
    """The Threads slot of a post that still owes its Sources reply and may be tried now, else None. Owed: the post is on
    Threads and there is no reply: it failed, or none was ever recorded (a post found live by the duplicate check). Never owed: the post or its Threads copy was withdrawn,
    the copy is gone, five tries are used, or the last try was less than REPLY_GAP_MINUTES ago."""
    slot = (post.get("platforms") or {}).get("threads") or {}
    if not slot.get("id") or slot.get("reply") or slot.get("removed") or slot.get("reply_gave_up"):
        return None
    # published, queued and web only: a post the desk has since held (2026-11-26-1613-1, "dek is about another company") gets no new line
    if post.get("status") not in ("published", "queued", "web") or post.get("withdrawn"):
        return None
    sent = desk._stamp(slot.get("at", ""))
    if not (slot.get("reply_error") or slot.get("reply_tries")) and sent and now - sent < timedelta(minutes=15):
        return None  # a post just sent: its own send is still writing the reply outcome
    if slot.get("reply_tries", 0) >= REPLY_MAX_TRIES:
        return None
    last = desk._stamp(slot.get("reply_at", ""))
    if last and now - last < timedelta(minutes=REPLY_GAP_MINUTES):
        return None
    return slot


def threads_reply_open(post):
    """True when a Threads post has no Sources reply and none is on its way: the scorecard's and the status's question."""
    slot = (post.get("platforms") or {}).get("threads") or {}
    return bool(slot.get("id") and not slot.get("reply") and not slot.get("removed")
                and post.get("status") in ("published", "queued", "web") and not post.get("withdrawn"))


def _page_live(url):
    """HTTP 200 for the story page, logged out. A page the site holds back answers 404: a reply must not link to it."""
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "boardread-desk"})
        with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def complete_threads_replies(client=None, now=None, page_live=None, limit=REPLY_PER_RUN):
    """Sends the Sources reply that a Threads post is missing. Returns [(post id, outcome)] and saves each post at once.
    The reply is the fixed linked line when the story page is live, else the plain line with no address (the same text the
    first send falls back to). Before sending it looks for a Sources reply already under the post and records that one."""
    now = now or desk.now()
    page_live = page_live or _page_live
    out = []
    for post, path in desk.posts():
        if len(out) >= limit:
            break
        slot = threads_reply_due(post, now)
        if slot is None:
            continue
        try:
            client = client or CLIENTS["threads"]()
        except Missing:
            return out  # not connected: nothing to complete, nothing to record
        slot["reply_tries"] = slot.get("reply_tries", 0) + 1
        slot["reply_at"] = now.isoformat(timespec="seconds")
        try:
            found = client.own_sources_reply(slot["id"])
            if found:
                slot["reply"] = {**found, "found": True}
                outcome = "already there"
            else:
                linked = page_live(story_page(post, "threads"))
                slot["reply"] = client.reply(slot["id"], threads_reply_text(post) if linked else threads_plain_reply_text(post))
                if not linked:
                    slot["reply_plain"] = True
                outcome = "sent" if linked else "sent plain (story page not live)"
            slot.pop("reply_gave_up", None)
        except Exception as e:  # noqa: BLE001  one post's refusal never stops the others
            msg = client._scrub(str(e))[:300] if hasattr(client, "_scrub") else str(e)[:300]
            slot["reply_error"] = msg
            # the post itself is gone from Threads (deleted by hand): no reply can ever land
            if re.search(r"4279009|media cannot be found|does not exist", msg) and "threads_publish" not in msg:
                slot["reply_gave_up"] = "the Threads post no longer exists"
            elif BLOCKED.search(msg):
                slot["reply_tries"] -= 1  # a rate limit is not a failed try; the gap still applies
                out.append((post["id"], f"rate limited: {msg[:80]}"))
                desk._save(path, post)
                break
            outcome = f"failed: {msg[:100]}"
        desk._save(path, post)
        out.append((post["id"], outcome))
    for r in out:
        print("threads replies: " + " | ".join(r))
    return out
