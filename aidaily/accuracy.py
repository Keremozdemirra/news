"""Gates on what a story's words claim against what its sources say (audit 2026-12-02, work package WP3).

The writer is a model; these checks are code. Each is one question a copy editor asks of a finished story:

  cause      A headline, dek or report that says one thing "caused" another needs a source sentence that says the same with
             the same certainty. The FAA headline "bad router installation caused the ground stop" stood on a hearing where
             the cause was "suspected" (2026-12-01-2011-1). A hedge the source makes ("suspected", "may", "appears",
             "alleged", "is set to") is carried over, never dropped.
  question   A headline does not state as said what the story or a source puts as a question ("questioned whether").
  poll       A poll story names the pollster, the scenario and the field dates when its source has them. "Lisnard passes
             Melenchon" held only if every centrist and conservative rival dropped out (2026-12-01-1915-2).
  event      When the sources' lead fact is a death, an arrest or a resignation, the headline or the dek says so. The
             Buffett tributes never said he died (2026-12-02-0825-1).
  sources    A newsroom credited under "Reported by" shares a name or a number with the headline: two Verge shopping
             roundups were credited on a stocks story (2026-11-30-1244-1).
  fragments  No sentence of the dek or report opens in lowercase after a cut attribution ("Aboud. the attacks",
             2026-12-01-1111-2), and no template placeholder is printed.

Two entry points per check: one for a story at write time (the sources' titles and summaries are at hand), one for a stored
post (only its words and its source addresses are). post_problems() is what desk.audit runs; copy.verify and copy.apply
run the story-side ones. Standard library only."""
import math
import re
from urllib.parse import urlsplit

from . import copy as C

# ---------------------------------------------------------------------------------------------------------------
# helpers

_ABBR_END = re.compile(r"(?:\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|Inc|Corp|Co|Ltd|Plc|St|Mr|Mrs|Ms|Dr|Prof|Sen|Rep|Gov|"
                       r"Gen|Lt|Col|Sgt|No|vs|Bros)|\b[A-Z]|\b[ap]\.m|\bU\.S)\.$")


def _sentences(text):
    """Sentences split on any full stop followed by a space, capital or not (a source summary is not always tidy), but not
    after an abbreviation: "conducted Nov. 25-27" is one sentence."""
    out = []
    for x in re.split(r"(?<=[.!?])\s+", text or ""):
        x = x.strip()
        if not x:
            continue
        if out and _ABBR_END.search(out[-1]):
            out[-1] += " " + x
        else:
            out.append(x)
    return out


def source_sentences(story):
    """Every sentence the copy may stand on, as (outlet, sentence): the lead's title and summary, then the other
    newsrooms' titles and summaries."""
    out = [(story.get("source", ""), s) for s in [story.get("title", "")] + _sentences(story.get("summary", "")) if s]
    for r in story.get("reports") or []:
        out += [(r.get("outlet", ""), s) for s in [r.get("title", "")] + _sentences(r.get("summary", "")) if s]
    return out


def _copy_sentences(copy):
    """(field, sentence) for the headline, the dek and each sentence of the report."""
    out = []
    for field in ("headline", "dek"):
        if (copy.get(field) or "").strip():
            out.append((field, copy[field].strip()))
    for s in C.sentences(C.body_of(copy.get("linkedin_post"))):
        out.append(("report", s))
    return out


# ---------------------------------------------------------------------------------------------------------------
# cause and certainty (1a)

# A verb of cause. "due to" is one only before a noun phrase ("due to a faulty cable"); before an infinitive it is a
# schedule ("is due to testify before Congress", 2026-11-30-0007-1). "for cause" is a dismissal, not a claim (2026-12-02-0604-1).
CAUSE_VERB = re.compile(
    r"\b(?:(?<!for )caus(?:e|es|ed|ing)|led to|leads? to|leading to|result(?:s|ed|ing)? (?:in|from)|as a result of|because(?: of)?|"
    r"owing to|trigger(?:s|ed|ing)?|stems? from|stemmed from|"
    r"due to(?=\s+(?:the|a|an|its|their|his|her|our|this|that|these|those|\d|[A-Z]|[a-z]+ing\b|(?:weak|strong|higher|lower|poor|"
    r"heavy|rising|falling|increased|decreased|slower|faster|lack|sharp|continued|ongoing|growing|mounting|technical)\b)))\b")
# What the source must hold for the copy to say "caused": a sentence of the same strength. "after" and "amid" are order in
# time, and "linked to" is a hedge; neither carries "caused".
CAUSE_MARK = re.compile(
    r"\b(?:caus(?:e|es|ed|ing)|root causes?|led to|leads? to|leading to|result(?:s|ed|ing)? (?:in|from)|as a result|because|"
    r"owing to|due to|trigger(?:s|ed|ing)?|stems? from|stemmed from|blam(?:e|es|ed|ing)|attribut(?:e|es|ed|ing) to|"
    r"responsible for|behind)\b", re.I)
# A source that doubts what it says, or reports a plan. Lower-case "may" only: "May 5" is a month. "could not" is a refusal,
# not a doubt.
HEDGE = re.compile(
    r"\b(?:suspect(?:s|ed)?|alleg(?:ed|edly|es|ing)|appear(?:s|ed|ing)?(?: to)?|apparent(?:ly)?|seem(?:s|ed)?|"
    r"reportedly|unconfirmed|preliminary|possibl[ey]|probabl[ey]|presumabl[ey]|believed to|thought to|said to|"
    r"speculat\w+|potential(?:ly)?|might|likely|unclear|not yet (?:known|clear|confirmed)|too early|"
    r"set to|expected to|poised to|understood to|understands|in talks|"
    r"could(?! not\b| n't\b))\b", re.I)
MAY = re.compile(r"\bmay\b(?! not\b)")  # case-sensitive: "May 5" is a month
MIN_SHARED = 2   # content stems a copy sentence and a source sentence share before they are "the same claim"
HEDGE_SHARED = 3 # the same, for a hedge the copy dropped: the claims must be near-identical to call it a drop


def _hedged(sentence):
    return bool(HEDGE.search(sentence) or MAY.search(sentence))


def _content(sentence):
    """A sentence's content stems without the words that only carry the cause or the hedge."""
    drop = C._stems(" ".join(m.group(0) for m in CAUSE_VERB.finditer(sentence)) + " " + " ".join(m.group(0) for m in HEDGE.finditer(sentence)))
    return C._stems(sentence, short=True) - drop


_CLAUSE = re.compile(r",|;|:|\s+[-\u2013\u2014]\s+|\s+(?:says?|said|after|as|while|but|although|though|amid|following)\s+", re.I)


_BIG_CLAUSE = re.compile(r";|\s+[-\u2013\u2014]\s+|\s+(?:but|while|although|though|whereas)\s+", re.I)


def _soft(sentence):
    """The source sentence gives a cause only as a suspicion: one of its main clauses holds both a cause marker and a hedge. A
    hedge about another matter in the same sentence ("... caused the stop, but more tests may follow") does not soften it."""
    return any(CAUSE_MARK.search(c) and _hedged(c) for c in _BIG_CLAUSE.split(sentence))


def _clauses(sentence):
    """(clause, hedged) pieces of a source sentence. The hedge in "Fed holds rates, says inflation may ease" belongs to the
    second piece: a headline that restates only the first has dropped nothing (reviewer note, 2026-12-02)."""
    return [(c.strip(), _hedged(c)) for c in _CLAUSE.split(sentence or "") if c and c.strip()]


def _matches(sentence, sources, need):
    mine = _content(sentence)
    return [(o, s) for o, s in sources if len(mine & _content(s)) >= need]


def cause_problems(story, copy):
    """A cause the copy states that no source sentence states as firmly, and a hedge a source makes that the copy drops."""
    sources = source_sentences(story)
    if not sources:
        return []
    out, seen = [], set()
    for field, sent in _copy_sentences(copy):
        if _hedged(sent):
            continue
        if CAUSE_VERB.search(sent):
            near = _matches(sent, sources, MIN_SHARED)
            firm = [s for _, s in near if CAUSE_MARK.search(s) and not _soft(s)]
            # one source sentence that gives the cause only as a suspicion outweighs a headline that states it flatly
            soft = [s for _, s in near if _soft(s)]
            if soft or not firm:
                why = (f"the source hedges it ({soft[0][:90]!r})" if soft else "no source sentence states that cause")
                out.append(f"{field}: states a cause the sources do not state as fact: {why}: {sent[:80]!r}")
                seen.add(sent)
                continue
        # the rest of the copy: a claim the source makes only as a suspicion or a plan, written as plain fact. Judged clause
        # by clause: the copy has dropped a hedge only when the clause it restates is the hedged one
        near = [(o, c, h) for o, s in sources for c, h in _clauses(s) if len(_content(sent) & _content(c)) >= HEDGE_SHARED]
        if near and all(h for _, _, h in near) and sent not in seen:
            out.append(f"{field}: drops the source's hedge ({near[0][1][:90]!r}): {sent[:80]!r}")
    return out


# ---------------------------------------------------------------------------------------------------------------
# polls (CA-03)

POLL = re.compile(r"\b(?:polls?|polling|pollsters?|surveys?|surveyed|Ifop|Ipsos|YouGov|Gallup|Elabe|Odoxa|Forsa|Infratest|"
                  r"Opinium|Savanta|Survation|Quinnipiac|Emerson|Morning Consult|Verian|Redfield)\b")
_POLLSTER = re.compile(r"\b((?:[A-Z][\w&.-]*)(?:\s+[A-Z][\w&.-]*){0,2})\s+(?:poll|survey|polling)\b")
_KNOWN_POLLSTER = re.compile(r"\b(Ifop(?:[- ]Fiducial)?|Ipsos|YouGov|Gallup|Elabe|Odoxa|Forsa|Infratest(?: dimap)?|Opinium|Savanta|"
                             r"Survation|Quinnipiac|Emerson|Morning Consult|Verian|Redfield(?: & Wilton)?|Pew|Harris|Toluna|"
                             r"Harris Interactive|Cluster17|Ipsos BVA|OpinionWay|BVA|Kantar|Sondaxe|Demoscopia|SWG|Demos)\b")
POLL_NOT_NAME = {"The", "A", "An", "New", "Latest", "Recent", "Opinion", "Public", "Exit", "Snap", "Online", "National", "Daily"}
SCENARIO = re.compile(r"\b(?:if\b|scenario|hypothetical|head-to-head|second round|first round|runoff|run-off|would (?:win|beat|"
                      r"face|qualify|lead|come)|assuming|were to|should (?:\w+ ){0,5}(?:drop|withdraw|step)|in a (?:match|contest|"
                      r"race)|dropped out|drop out|stood down|step aside)\b", re.I)
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
FIELD_DATES = re.compile(rf"\b(?:conducted|carried out|fielded|surveyed|interviewed|taken|held|between|from)\b[^.]{{0,70}}?"
                         rf"(?:{MONTH}\s+\d{{1,2}}|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH})", re.I)
DATE_IN_COPY = re.compile(rf"\b(?:{MONTH}\s+\d{{1,2}}|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH})", re.I)


def poll_facts(sources):
    """{"pollster": name or "", "scenario": sentence or "", "dates": sentence or ""} from the source sentences that talk about a
    poll."""
    out = {"pollster": "", "scenario": "", "dates": ""}
    for _, s in sources:
        if not POLL.search(s):
            continue
        k = _KNOWN_POLLSTER.search(s)
        m = _POLLSTER.search(s)
        if not out["pollster"]:
            if k:
                out["pollster"] = k.group(1)
            elif m and m.group(1).split()[0] not in POLL_NOT_NAME:
                out["pollster"] = m.group(1)
        if not out["scenario"] and SCENARIO.search(s):
            out["scenario"] = s
        if not out["dates"] and FIELD_DATES.search(s):
            out["dates"] = s
    return out


def poll_problems(story, copy):
    """A poll story states the pollster, the scenario and the field dates its source gives, in the headline or the dek."""
    head, dek = copy.get("headline") or "", copy.get("dek") or ""
    if not POLL.search(f"{head} {dek}"):
        return []
    facts = poll_facts(source_sentences(story))
    seen = f"{head} {dek}"
    out = []
    if facts["pollster"] and not re.search(re.escape(facts["pollster"].split()[0]), seen, re.I):
        out.append(f"poll story leaves out the pollster ({facts['pollster']})")
    if facts["scenario"] and not SCENARIO.search(seen) and not re.search(r"\b(?:runoff|round|scenario|hypothetical)\b", seen, re.I):
        out.append(f"poll story states a result that holds in a scenario the headline and dek do not give ({facts['scenario'][:90]!r})")
    if facts["dates"] and not DATE_IN_COPY.search(seen):
        out.append(f"poll story leaves out the field dates ({facts['dates'][:90]!r})")
    return out


# ---------------------------------------------------------------------------------------------------------------
# the event the story is about (1b)

# family: (what a source says, what the copy may say). The source side is strict: a lead fact. The copy side is loose: any
# honest way of saying it.
OFFICE = (r"(?:CEO|chief executive|chief|chair(?:man|woman|person)?|president|prime minister|premier|minister|secretary|"
          r"director|governor|chancellor|coach|manager|head|leader|boss|commissioner|governor|general|editor|principal)")
EVENTS = {
    "death": (r"\b(?:died|dies|dead|death|deaths|passed away|passes away|obituary|funeral|in memoriam|has died|dies at)\b",
              r"\b(?:died|dies|dead|death|deaths|passed away|passes away|obituary|funeral|killed|kills)\b"),
    "arrest": (r"\b(?:arrest(?:s|ed)?|detain(?:s|ed)|taken into custody|indict(?:s|ed|ment)|jailed)\b",
               r"\b(?:arrest\w*|detain\w*|custody|indict\w*|charge[sd]?|jail\w*|held|seiz\w+|remand\w*)\b"),
    # a departure of a person from an office. Not a court "dismissing" a suit, not a company "firing" 5% of its staff: those are
    # routine news with a hundred honest phrasings (reviewer note, 2026-12-02)
    "resignation": (r"\b(?:resign(?:s|ed|ation|ing)?|steps? down|stepped down|stepping down|steps? aside|stepped aside|quits?|"
                    r"to leave office|to step down|"
                    rf"(?:ousted|sacked|dismissed|fired|removed|ousts|sacks|dismisses|fires|removes)\s+(?:as\s+)?(?:\w+['’]?s?\s+){{0,3}}?{OFFICE}|"
                    rf"{OFFICE}\s+(?:is\s+|was\s+|has been\s+)?(?:ousted|sacked|dismissed|fired|removed))\b",
                    r"\b(?:resign\w*|steps? (?:down|aside)|stepped (?:down|aside)|stepping (?:down|aside)|quits?|quit|ousts?|ousted|"
                    r"sacks?|sacked|dismiss\w*|fires?|fired|removes?|removed|exits?|leaves?|leaving|left|departs?|departure|out as|"
                    r"replaced?|replaces?|retire\w*|to go|goes|vacat\w+|ends? (?:his|her|their) tenure|toppl\w+|throws? out|"
                    r"thrown out|ejects?|ousting)\b"),
}
_EVENT_SRC = {k: re.compile(v[0], re.I) for k, v in EVENTS.items()}
_EVENT_COPY = {k: re.compile(v[1], re.I) for k, v in EVENTS.items()}
# a headline or dek that mourns or honours: it needs the event stated beside it
HONOUR = re.compile(r"\b(?:tributes?|pays? tribute|remembers?|remembered|mourns?|mourning|honou?rs?|condolences|farewell|legacy|"
                    r"in memory|reacts? to)\b", re.I)


def lead_events(story):
    """The event families that lead the sources: the lead's title says it, or at least half of the newsrooms (two, when more
    than two) say it in a title or the first sentence of their report."""
    pieces = [(story.get("title", ""), story.get("summary", ""))] + [(r.get("title", ""), r.get("summary", ""))
                                                                      for r in story.get("reports") or []]
    n = len(pieces)
    need = max(1, math.ceil(n / 2))
    if n > 2:
        need = max(2, need)
    found = []
    for kind, rx in _EVENT_SRC.items():
        hits = [bool(rx.search(t) or rx.search((_sentences(sm) or [""])[0])) for t, sm in pieces]
        if rx.search(pieces[0][0]) or sum(hits) >= need:
            found.append(kind)
    return found


def event_problems(story, copy):
    """The event the sources lead with, named in the headline or the dek."""
    seen = f"{copy.get('headline') or ''} {copy.get('dek') or ''}"
    leads = lead_events(story)
    out = [f"the sources lead with a {kind} the headline and dek never state" for kind in leads if not _EVENT_COPY[kind].search(seen)]
    if HONOUR.search(copy.get("headline") or "") and "death" not in leads and not _EVENT_COPY["death"].search(seen) and not out:
        out.append("headline honours or remembers someone and never says what happened")
    return out


# ---------------------------------------------------------------------------------------------------------------
# sources that belong to the story (1e)

SHOPPING = re.compile(r"\b(?:deals|discounts?|coupons?|promo(?:tion)? codes?|gift (?:guide|ideas)|buying guide|bargains|"
                      r"reviews?|hands-on|unboxing)\b", re.I)
GENERIC = {"2026", "2025", "news", "story", "article", "report", "reports", "says", "said", "about", "after", "with", "from", "this",
           "that", "what", "when", "will", "over", "into", "amid", "more", "than", "year", "week", "today", "latest", "update",
           "live", "world", "business", "markets", "market", "company", "companies", "week's", "html", "amp", "index"}


def _tokens(slug):
    return [t for t in re.split(r"[^A-Za-z0-9]+", C._fold(slug).lower()) if t]


def _p4(text):
    """Four-letter prefixes of the content words: "resigns" and "resignation" meet."""
    return {w[:4] for w in C._stems(text, short=False) if len(w) >= 4} | {t[:4] for t in _tokens(text) if len(t) >= 3 and t not in GENERIC
                                                                           and t not in C.FILLER and not t.isdigit()}


def _p3(text):
    """Three-letter prefixes of every word: a name and its adjective ("Spain", "Spanish"; "Fed", "Federal") meet."""
    return {t[:3] for t in _tokens(text) if len(t) >= 3 and not t.isdigit()}


def _anchors(text):
    """What a headline is about: its numbers (two digits or more, not a bare year) and its names (capitalised words, the
    first included: "Stocks", "Nvidia")."""
    nums = {n for n in C._numbers(text) if len(n.replace(".", "")) >= 2 and n not in {"2026", "2025"}}
    names = {C._fold(w).lower()[:3] for w in re.findall(r"\b[A-ZÀ-ÖØ-Þ][\w&'’-]{2,}", text or "")}
    return nums, names - {w[:3] for w in C.FILLER | GENERIC}


def slug_words(url):
    """The words in a source address's last meaningful path piece, [] when it holds none (an opaque id)."""
    path = [p for p in urlsplit(url or "").path.split("/") if p]
    best = []
    for p in path:
        words = [t for t in _tokens(re.sub(r"\.(?:html?|php|aspx?|cms)$", "", p)) if not t.isdigit() or len(t) == 4]
        if len([w for w in words if w.isalpha()]) > len([w for w in best if w.isalpha()]):
            best = words
    return best if len([w for w in best if w.isalpha()]) >= 3 else []


def related(headline, text, title=""):
    """The text (a source's title, summary or address words) is about the headline's story: it shares a number or a name
    with the headline, or two content words. A shopping page under a news headline needs two shared names or numbers, not
    one: a deals roundup says "Thanksgiving" and "Cyber Monday" without being about the stock market."""
    nums, names = _anchors(headline)
    anchors = len(nums & C._numbers(text)) + len(names & _p3(text))
    if SHOPPING.search(f"{title} {text}") and not SHOPPING.search(headline):
        return anchors >= 2
    return anchors >= 1 or len(_p4(headline) & _p4(text)) >= 2


def unrelated_reports(story, headline, dek=""):
    """The other newsrooms' reports that are not about the story: they share no name or number with the headline, the dek or
    the lead report, and a shopping page shares two with the headline alone. The lead outlet is the story's own and is never
    one of them. A report with no text cannot be judged."""
    lead = f"{story.get('title', '')} {story.get('summary', '')}"
    out = []
    for r in story.get("reports") or []:
        text = f"{r.get('title', '')} {r.get('summary', '')}"
        if not text.strip():
            continue
        if related(headline, text, r.get("title", "")):
            continue
        # the dek and the lead report say the story in other words; a roundup of deals is not rescued by either, because the
        # clustering that put it here shares a "Cyber Monday" with the lead
        if not SHOPPING.search(text) and (related(dek, text) or related(lead, text)):
            continue
        out.append(r)
    return out


def _link_verdicts(story, headline, dek, bad):
    """{outlet: [True/False per judged page]} for every credited page: each report by its text, every other link by the
    words of its address. A page with an opaque address (an id) is not judged."""
    from . import outlets as O
    lead = f"{story.get('title', '')} {story.get('summary', '')}"
    verdict = {}
    reported = set()
    for r in story.get("reports") or []:
        if r.get("url"):
            reported.add(r["url"])
        if (r.get("title") or r.get("summary")) and r.get("outlet"):
            verdict.setdefault(r["outlet"], []).append(r not in bad)
    for u in story.get("links") or []:
        if u in reported or u == story.get("url"):
            continue
        words = slug_words(u)
        if not words:
            continue
        text = " ".join(words)
        ok = related(headline, text, text) or (not SHOPPING.search(text) and (related(dek, text) or related(lead, text)))
        verdict.setdefault(O.outlet_of(u), []).append(ok)
    return verdict


def drop_unrelated_sources(story, headline, dek=""):
    """Remove the newsrooms none of whose pages is about the story from its credited lists (newsrooms, outlets, timeline,
    links, reports); returns the names dropped. The page's "checked against N newsrooms" counts what is left. The lead outlet
    stays: it is the story."""
    from . import outlets as O
    bad = unrelated_reports(story, headline, dek)
    verdict = _link_verdicts(story, headline, dek, bad)
    names = {o for o, v in verdict.items() if v and not any(v)} - {story.get("source", "")}
    if not names:
        return []
    story["reports"] = [r for r in story.get("reports") or [] if r.get("outlet") not in names]
    for key in ("newsrooms", "outlets"):
        if story.get(key):
            story[key] = [n for n in story[key] if n not in names]
    if story.get("timeline"):
        story["timeline"] = [t for t in story["timeline"] if t and t[0] not in names]
    if story.get("links"):
        # a newsroom's other pages (the second Verge roundup had no report text of its own) go with it
        story["links"] = [u for u in story["links"] if O.outlet_of(u) not in names]
    story["dropped_sources"] = sorted(names)
    return sorted(names)


def source_problems(post):
    """Credited source addresses of a stored post that share nothing with its words: the address words are all a stored post
    keeps of a source's title. An address with no readable words (an opaque id) cannot be judged and passes. The headline
    is tried first, then the dek and the report, which paraphrase it ("Spanish voters" under a "spain-votes" address)."""
    head = (post.get("headlines") or [post.get("headline") or ""])[0] or ""
    whole = f"{head} {post.get('dek') or ''} {post.get('body') or ''}"
    out = []
    # every page the post credits, not only the five it prints: the WSJ page about Jensen Huang was the sixth link under the
    # Buffett post (2026-12-02-0825-1) and "The Wall Street Journal" stood in its "Reported by" list
    urls = list(dict.fromkeys(u for u in (post.get("source_urls") or []) + (post.get("links") or []) + (post.get("urls") or [])
                              if isinstance(u, str)))
    for u in urls:
        words = slug_words(u)
        if not words:
            continue
        text = " ".join(words)
        # a shopping page is judged on the headline alone: the dek of the Thanksgiving stocks story mentions Cyber Monday
        if not related(head, text, text) and (SHOPPING.search(text) or not related(whole, text, text)):
            out.append(f"credited source shares nothing with the headline: {urlsplit(u).hostname}/{'-'.join(words)[:60]}")
    return out


# ---------------------------------------------------------------------------------------------------------------
# lowercase starts and template fragments (1f)

PLACEHOLDER = re.compile(r"\{[A-Za-z_][\w.]*\}|\[(?:[A-Z_]{3,}|\w+ here|insert[^\]]*)\]|<[a-z]+>|%[sd]|\bundefined\b|"
                         r"\bTODO\b|\bNaN\b|lorem ipsum|\bN/A\b|\bXXX+\b|\.\.\.\.")
DOUBLED = re.compile(r"\b([A-Za-z]{3,})\s+\1\b", re.I)
_DOUBLE_OK = {"that", "had", "very", "bye", "new", "york", "pago", "boutros"}


def fragments(text):
    """What is left of a sentence cut in two: a lowercase start (a cut attribution leaves "Aboud. the attacks"), a placeholder, a
    repeated word, a bracket or quote that never closes."""
    from . import postcheck
    out = [f"lowercase start ({bit!r})" for bit in postcheck.lowercase_starts(text)]
    m = PLACEHOLDER.search(text or "")
    if m:
        out.append(f"template placeholder ({m.group(0)!r})")
    for m in DOUBLED.finditer(text or ""):
        if m.group(1).lower() not in _DOUBLE_OK:
            out.append(f"repeated word ({m.group(0)!r})")
    if (text or "").count("(") != (text or "").count(")"):
        out.append("a bracket never closes")
    if len(re.findall(r"[\"“”]", text or "")) % 2:
        out.append("a quote never closes")
    return out


def fragment_problems(post_or_copy):
    """fragments() over the dek and the report of a post (keys dek, body) or of a story (dek, linkedin_post)."""
    dek = post_or_copy.get("dek") or ""
    body = post_or_copy.get("body") if "body" in post_or_copy else post_or_copy.get("linkedin_post")
    out = []
    for field, text in (("dek", dek), ("body", body or "")):
        out += [f"{field}: {x}" for x in fragments(text)]
    return out


# ---------------------------------------------------------------------------------------------------------------
# entry points

# A question somebody asks is no statement: "Nadella says AI may not leave humanity better off" stood over a dek that said he "questioned
# whether" it will (2026-12-28-0755-1)
QUESTIONED = re.compile(r"\b(?:question(?:s|ed|ing)?|ask(?:s|ed|ing)?|wonder(?:s|ed|ing)?|doubt(?:s|ed|ing)?)\b[^.?!]{0,40}?\bwhether\b", re.I)
STATED = re.compile(r"\b(?:says?|said|warns?|warned|argues?|argued|believes?)\b", re.I)
ASKED = re.compile(r"\?|\b(?:whether|asks?|asked|questions?|questioned|wonders?|wondered|doubts?|doubted)\b", re.I)


def question_problems(story, copy):
    """A headline that states as said what the dek, the report or a source puts as a question."""
    head = (copy.get("headline") or "").strip()
    if not STATED.search(head) or ASKED.search(head):
        return []
    mine = _content(head)
    for s in [s for _, s in _copy_sentences(copy)[1:] + source_sentences(story)]:
        if QUESTIONED.search(s) and len(mine & _content(s)) >= HEDGE_SHARED:
            return [f"headline: states as said what is put as a question ({s[:90]!r}): {head[:80]!r}"]
    return []


def writer_problems(story, copy):
    """What copy.verify adds for a story at write time (sources at hand): cause and hedge, question, poll, event."""
    return cause_problems(story, copy) + question_problems(story, copy) + poll_problems(story, copy) + event_problems(story, copy)


AUDIT_UNRELATED_MIN = 2   # unrelated credited pages before the audit holds a stored post
EVENT_SLUG_MIN = 2   # source addresses that name the event before a stored post is held for leaving it out


def event_post_problems(post):
    """The same event rule for a stored post, from what it keeps of its sources: their address words."""
    head = (post.get("headlines") or [post.get("headline") or ""])[0] or ""
    seen = f"{head} {post.get('dek') or ''}"
    out = []
    slugs = [" ".join(slug_words(u)) for u in (post.get("source_urls") or post.get("urls") or []) if isinstance(u, str)]
    for kind, rx in _EVENT_SRC.items():
        if sum(bool(rx.search(s)) for s in slugs) >= EVENT_SLUG_MIN and not _EVENT_COPY[kind].search(seen):
            out.append(f"sources lead with a {kind} the headline and dek never state")
    if HONOUR.search(head) and not _EVENT_COPY["death"].search(seen) and not out:
        out.append("headline honours or remembers someone and never says what happened")
    return out


def post_problems(post):
    """What desk.audit asks of a stored post for these checks."""
    # a stored post keeps only its sources' address words, which a paraphrasing newsroom can fail to share with the headline
    # ("stock-futures-hold-on-to-gains-as-nvidia-ceo-readies-for-congress" under "Nasdaq edges higher ... chip stocks").
    # One such page is the writer-side gate's job (copy.apply uncredits it with the full text at hand); the audit holds a post
    # only when two pages at once are off, the Verge roundup pair of 2026-11-30-1244-1
    srcs = source_problems(post)
    return event_post_problems(post) + (srcs if len(srcs) >= AUDIT_UNRELATED_MIN else []) + fragment_problems(post)
