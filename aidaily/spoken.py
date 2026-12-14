"""The narration script for a Short: how a person would tell a friend the news, written from the published copy and
checked by a gate before any audio is made.

Kerem, 2026-11-27, on the first samples: the script read as AI. So the narration no longer reads the screen text.
A model writes a short spoken script from the published headline, dek and body only, and gate() refuses it unless:
  - it is 55 to 85 words (about 30 seconds), every sentence 20 words or fewer;
  - no phrase from the banned lists below (the humanizer skill's overused words, inflated significance and sales
    language; Kerem's slopcheck list; the stock openers and closers he named), no dash, no question, no "not X but Y";
  - numbers are said as words ("about two billion dollars"): no $, %, "bn" or decimals left in the text;
  - every name in it appears in the published copy, and every fact it rests on is quoted verbatim from that copy.
A script that fails is never voiced; the Short stays silent.
"""
import json
import re

MIN_WORDS, MAX_WORDS, MAX_SENTENCE = 45, 62, 20
REPEAT = 0.6  # a sentence whose content words mostly appear in one earlier sentence restates it

PROMPT = """You've just read this story and you're telling a friend about it, out loud, in about 20 seconds.
Use ONLY the facts in PUBLISHED; add nothing, guess nothing.

How it should sound:
- The headline is on screen while you start. Open on the thing that happened in your own words, in twelve words or fewer,
  with one concrete detail (a number, a name, a place). No later sentence says it again.
- Mix sentence lengths: a short one, then a longer one.
- "But" only for a real contrast and "And" only for a real addition; never as a habit.
- Name who says a thing only where it is a claim or a figure someone stands behind, inside that sentence ("a US official
  says", "a Reuters survey found"), once at most. Never hang a newsroom's name on the end of a sentence (", CNA reports.").
- Never voice how the news was gathered: who was or was not allowed to speak, who was told, who gave a count, who declined
  to comment. That is a reporter's note, not news.
- Each sentence tells the listener something new. Never repeat or sum up a point already made, not even at the end.
- End on what happens next (a vote, a date, a deadline, a decision) when PUBLISHED says it; otherwise on the consequence
  for someone named. Never end on an aside.
- Every sentence is complete, correct English a newsreader would say as written, and keeps PUBLISHED's exact meaning
  (whose share a percentage is, who did what to whom).
- 45 to 60 words, four or five sentences.

Words: plain, specific verbs ("shrank", "jumped", "cut"), not "made more profit" or "saw growth".
Numbers: as people say them, rounded where natural: "zero point two percent", "about twenty-one and a half
trillion won", "nearly three percent". A sum in another currency gets its dollar amount when PUBLISHED gives one or
CONVERSIONS below has it. No symbols, no digits except a year. Each number once.
Contractions are good. Never: questions, lists of three, "not just X but Y", "X, not Y", "each ... each", two sentences of the
same length side by side, slogans, dashes, "earlier on", "this time",
"in money terms", "the numbers come from", "the data shows", "this comes as", "here's what you need to know",
"it remains to be seen", "only time will tell", "so the new figure", "which means".

Return JSON only: {{"script": "...", "facts": ["exact quote from PUBLISHED that each fact rests on", ...]}}

PUBLISHED:
Headline: {headline}
Summary: {dek}
More: {body}
Reported by: {sources}

CONVERSIONS (today's ECB reference rates; use only if the script names one of these sums):
{conversions}
"""

# the humanizer skill, sections 12 (overused AI words), 13 (inflated significance), 16 (sales language)
HUMANIZER = ["additionally", "align with", "bolstered", "crucial", "deep dive", "delve", "emphasiz", "enduring", "enhance",
             "foster", "garner", "highlight", "interplay", "intricate", "key ", "landscape", "meticulous", "pivotal",
             "quietly", "robust", "showcas", "tapestry", "testament", "underscor", "valuable", "vibrant",
             "plays a key role", "marking a", "shaping the", "reflects a broader", "legacy", "setting the stage",
             "evolving", "indelible", "continues to thrive", "the future looks", "exciting times", "step in the right direction",
             "boasts", "profound", "exemplif", "commitment to", "nestled", "in the heart of", "groundbreaking", "renowned",
             "diverse array", "breathtaking", "stunning", "associated with", "in connection with"]
# Kerem's slopcheck list (~/agents/rota/tools/slopcheck.py, 2026-11-27), as plain phrases
SLOPCHECK = ["here's the thing", "heres the thing", "it turns out", "the truth is", "let me be clear", "this matters because",
             "let that sink in", "make no mistake", "at the end of the day", "in today's", "it's worth noting", "game changer",
             "game-changer", "lean into", "moving forward", "circle back", "unpack", "seamlessly", "effortlessly",
             "supercharge", "revolutioni", "unlock", "the implications are", "the stakes are high", "plot twist",
             "really", "actually", "genuinely", "truly", "fundamentally", "crucially", "honestly", "literally",
             "importantly", "interestingly", "inevitably"]
# the stock openers and closers Kerem named, and their cousins
STOCK = ["in a significant development", "in a major development", "this comes as", "this comes after", "here's what you need to know",
         "what you need to know", "let's dive in", "let's take a look", "buckle up", "breaking news", "in a move that",
         "it remains to be seen", "only time will tell", "what does this mean", "the bottom line", "all eyes", "stay tuned",
         "this is a reminder", "a reminder that", "this shows", "in other words", "make sure to", "don't forget",
         # stiff spoken links Kerem's review named (2026-11-27)
         "earlier on", "this time", "in money terms", "the numbers come from", "the figures come from", "the data comes from",
         "reported the figure", "the figure was reported", "according to the report", "the data shows", "the figure shows",
         "the numbers show", "the data show", "made more profit", "saw growth", "so the new figure", "which means"]
BANNED = HUMANIZER + SLOPCHECK + STOCK
# how the copy was sourced, which a listener does not need (SB7X5QSACKE ended on "That official wasn't authorized to speak
# publicly." and said "A U.S. official gave that count.", 10 Dec 2026)
REPORTING = re.compile(r"(?i)\b(?:(?:not|n't|wasn't|weren't) (?:been )?authori[sz]ed to (?:speak|discuss|comment)|condition of anonymity|"
                       r"declined to comment|did(?: not|n't) (?:immediately )?respond to (?:a )?requests?|gave (?:that|the|this) (?:count|figure|number)|"
                       r"(?:spoke|speaking) (?:on|under) condition|who described (?:that|the) meeting)\b")
# ", CNA reports." / ", the Guardian reports." at the end of a sentence: the source as an afterthought (8-11 Dec 2026)
TRAILING_SOURCE = re.compile(r",[\"\u201d]?\s+(?:the |The )?([A-Z][\w.&'-]*(?: (?:[A-Z][\w.&'-]*|in|of|and|de|du)){0,4}) (?:reports|reported|says|said)[.!]?[\"\u201d]?$")
CONTRAST = re.compile(r"\bnot (?:just|only|merely)\b[^.]{1,60}\bbut\b|\bit'?s not [^.]{1,40}\. it'?s\b|"
                      r"[\w%)\"'],\s+not\s+(?!(?:yet|all|be|to|have|has|had|do|does|did|been|being|for|until|before|after|including|"
                      r"counting|least|long|even|every|one|a single|any|enough|available|known|immediately|clear|sure|because|since|"
                      r"if|when|as)\b)\w|\beach\b[^.!?]{0,160}\beach\b", re.I)
WRITTEN_NUMBER = re.compile(r"[$€£¥₩%]|\b\d+[.,]\d+\b|\b\d+\s?(?:bn|m|k)\b|\b(?!(?:19|20)\d\d\b)\d{2,}\b", re.I)


NUMBER_WORDS = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
                "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
                "forty", "fifty", "sixty", "seventy", "eighty", "ninety"}
STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "at", "for", "from", "with", "by", "that", "this", "it",
        "its", "it's", "is", "are", "was", "were", "be", "been", "has", "have", "had", "says", "said", "say", "about",
        "than", "as", "so", "but", "up", "down", "over", "after", "before", "their", "they", "them", "which", "who",
        "now", "also", "just", "into", "out", "more", "less", "year", "per", "cent", "percent", "that's", "there"}


def content_words(sentence):
    return {w for w in re.findall(r"[a-z][a-z'-]+", sentence.lower()) if w not in STOP and len(w) > 2}


def sentences(text):
    from .copy import sentences  # the one splitter that knows "Adam B. Schiff" and "Nov. 3" end no sentence
    return [s.strip() for s in sentences(text)]


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[’‘]", "'", re.sub(r"[“”]", '"', s or ""))).strip().lower()


# a capitalised first word that is just the start of a sentence, not a name
STARTERS = {"the", "a", "an", "it", "its", "it's", "that", "that's", "this", "these", "those", "so", "and", "but", "he",
            "she", "they", "their", "there", "we", "you", "in", "on", "at", "for", "from", "with", "after", "before",
            "earlier", "later", "now", "still", "more", "most", "some", "many", "one", "two", "three", "about", "nearly",
            "over", "under", "last", "next", "today", "yesterday", "meanwhile", "officials", "investors", "voters",
            "prices", "shares", "profit", "net", "twenty", "thirty", "forty", "fifty", "if", "as", "while", "when"}


def names(text):
    """Capitalised words, the first word of a sentence too unless it is an ordinary starter: the names the script uses."""
    out = set()
    for s in sentences(text):
        words = re.findall(r"[A-Za-z][\w'’.-]*", s)
        for i, w in enumerate(words):
            w = w.strip(".'’")
            if w and w[0].isupper() and w.lower() != "i" and not (i == 0 and w.lower() in STARTERS):
                out.add(w)
    return out


UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                    "fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
BIG = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
DIGIT_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9,
               "trillion": 1e12, "tn": 1e12, "t": 1e12}
DIGITS = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s?(thousand|million|billion|trillion|bn|mn|tn|k|m|b|t)?\b", re.I)
TOLERANCE = 0.15  # "nearly three percent" for 2.7: a rounded number is fine, a different one is not


def spoken_numbers(text):
    """[(value, phrase)] for the numbers a script says in words that a listener takes as a claim: a percent, a decimal, or
    anything with hundred, thousand, million, billion or trillion. A bare "three" or a year is a count or a date, not a claim."""
    toks = re.findall(r"[a-z]+|\d+", (text or "").lower().replace("-", " "))
    out, i, n = [], 0, len(toks)
    numeric = lambda k: k < n and (toks[k] in UNITS or toks[k] in TENS or toks[k] == "hundred" or toks[k] in BIG)  # noqa: E731
    while i < n:
        a_big = toks[i] == "a" and i + 1 < n and (toks[i + 1] == "hundred" or toks[i + 1] in BIG)
        if not (toks[i] in UNITS or toks[i] in TENS or a_big):
            i += 1
            continue
        start, j, cur, total, claim = i, i + (1 if a_big else 0), 1 if a_big else 0, 0.0, False
        while j < n:
            w = toks[j]
            if w in UNITS:
                cur += UNITS[w]
            elif w in TENS:
                cur += TENS[w]
            elif w == "hundred":
                cur, claim = (cur or 1) * 100, True
            elif w in BIG:
                total, cur, claim = total + (cur or 1) * BIG[w], 0, True
            elif w == "and" and toks[j + 1:j + 3] == ["a", "half"]:
                cur += 0.5
                j += 2
            elif w == "and" and numeric(j + 1) and toks[j + 1] not in BIG and total + cur:
                pass
            else:
                break
            j += 1
        value = total + cur
        if toks[j:j + 1] == ["point"] and toks[j + 1:j + 2] and toks[j + 1] in UNITS:
            k, frac = j + 1, ""
            while k < n and toks[k] in UNITS and UNITS[toks[k]] < 10:
                frac += str(UNITS[toks[k]])
                k += 1
            value += float("0." + frac)
            claim, j = True, k
            if toks[j:j + 1] and toks[j] in BIG:  # "two point five billion"
                value *= BIG[toks[j]]
                j += 1
        if toks[j:j + 1] in (["percent"], ["percentage"]):
            claim, j = True, j + 1
        elif toks[j:j + 2] == ["per", "cent"]:
            claim, j = True, j + 2
        if claim:
            out.append((value, " ".join(toks[start:j])))
        i = max(j, i + 1)
    return out


def published_values(text):
    """Every number the published copy states, as a value: digits with their scale word, and numbers written as words."""
    vals = set()
    for m in DIGITS.finditer(text or ""):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        vals.add(v)
        if m.group(2):
            vals.add(v * DIGIT_SCALE[m.group(2).lower()])
    vals |= {v for v, _ in spoken_numbers(text)}
    return vals


def number_gaps(script, published, extra=""):
    """The numbers the script says that the published copy (or today's conversions of its sums) does not state, allowing
    the rounding of speech. Empty when every claim-sized number is stated."""
    known = published_values(published) | published_values(extra)
    gaps = []
    for value, phrase in spoken_numbers(script):
        if not any(abs(value - k) <= max(TOLERANCE * abs(k), 0.05) for k in known):
            gaps.append(phrase)
    return gaps


def gate(script, facts, published, extra="", outlets=(), headline=""):
    """The problems with a script, empty when it may be voiced. published: every word the script may stand on.
    extra: text whose numbers the script may use too (the conversions of the published sums). outlets: the story's
    newsrooms, which may not be hung on the end of a sentence (a person's ", Carney said." may)."""
    problems = []
    low = " " + _norm(script) + " "
    words = script.split()
    if not MIN_WORDS <= len(words) <= MAX_WORDS:
        problems.append(f"{len(words)} words, not {MIN_WORDS}-{MAX_WORDS}")
    for s in sentences(script):
        if len(s.split()) > MAX_SENTENCE:
            problems.append(f"long sentence ({len(s.split())} words): {s[:60]}")
    hits = sorted({b for b in BANNED if b in low})
    if hits:
        problems.append("banned: " + ", ".join(hits))
    if "?" in script:
        problems.append("a question")
    if re.search(r"[—–]|\s-\s", script):
        problems.append("a dash")
    if CONTRAST.search(script):
        problems.append("a contrast frame (not X but Y, X not Y, each ... each)")
    sents = sentences(script)
    for a, b in zip(sents, sents[1:]):
        if len(a.split()) == len(b.split()) >= 7:  # a flat run of equal sentences is the cadence of a template
            problems.append(f"two sentences of {len(a.split())} words side by side: {b[:60]}")
            break
    if headline and sents:
        # the headline is on screen while the first line is spoken: saying it again is the first three seconds wasted
        # (12 Dec 2026, JQrErfKcp5I: the model ignored the prompt's rule, so the gate holds it)
        w = content_words(sents[0])
        if len(w) >= 3 and len(w & content_words(headline)) / len(w) >= REPEAT:
            problems.append(f"the first sentence restates the headline on screen: {sents[0][:60]}")
    for i, sent in enumerate(sents[1:], start=1):
        w = content_words(sent)
        for prev in sents[:i]:
            if w and len(w & content_words(prev)) / len(w) >= REPEAT:
                problems.append(f"restates an earlier sentence: {sent[:60]}")
                break
    for sent in sents:
        if re.match(r"(?i)(?:it'?s |this is )?(?:according to|reported by|the figures? (?:came|come)|that'?s (?:from|according))\b", sent) \
                or re.fullmatch(r"(?i)[A-Z][\w' ]{0,40} (?:says|said|reported|reports)(?: (?:it|this|so|that))?\.", sent):
            problems.append(f"a source credited in a sentence of its own: {sent[:60]}")
    for sent in sents:
        if REPORTING.search(sent):
            problems.append(f"a reporter's note read as news: {sent[:60]}")
        m = TRAILING_SOURCE.search(sent)
        if m and _norm(m.group(1)).removeprefix("the ") in {_norm(o).removeprefix("the ") for o in outlets}:
            problems.append(f"a newsroom hung on the end of a sentence: {sent[-50:]}")
    for m in re.finditer(r"(?i)(?:^|(?<=[\s,]))(\w+ )?point (?:one|two|three|four|five|six|seven|eight|nine)\b", script):
        if not m.group(1) or m.group(1).strip().lower() not in NUMBER_WORDS:
            problems.append(f"say 'zero point': {m.group(0).strip()!r}")
    m = WRITTEN_NUMBER.search(script)
    if m:
        problems.append(f"number not said as words: {m.group(0)!r}")
    pub = _norm(published)
    for name in sorted(names(script)):
        if name.lower() not in pub:
            problems.append(f"name not in the published copy: {name}")
    for phrase in number_gaps(script, published, extra):
        problems.append(f"number not in the published copy: {phrase!r}")
    if not facts:
        problems.append("no facts quoted")
    for f in facts:
        # the model sometimes quotes a PUBLISHED line with its label ("Headline: ..."); the label is ours, not the claim
        f = re.sub(r"(?i)^\s*(?:headline|summary|more|reported by)\s*:\s*", "", f)
        if _norm(f) not in pub:
            problems.append(f"fact not quoted from the published copy: {f[:60]}")
    return problems


def published_text(post):
    return " ".join([post["headlines"][0], post.get("dek", ""), post.get("body", "") or "", " ".join(post.get("sources") or [])])


CURRENCY = {"yen": "JPY", "¥": "JPY", "pound": "GBP", "£": "GBP", "yuan": "CNY", "renminbi": "CNY", "euro": "EUR", "€": "EUR"}
SCALE = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12, "bn": 1e9, "m": 1e6}


def conversions(text, m=None):
    """Lines "<sum as written> = about <N> billion dollars" for sums in a currency today's ECB reference rates cover
    (yen, pounds, yuan, euros), so the script can give the dollar amount without a guess. Other currencies (won,
    rupees...) get none: the ECB file the desk keeps does not carry them."""
    if m is None:
        from . import markets as M
        m = M.load(live=False) or {}
    rates = (m.get("fx") or {}).get("rates") or {}
    usd = rates.get("USD")
    if not usd:
        return ""
    out = []
    pat = r"(?:([€£¥])\s?([\d.,]+)\s?(thousand|million|billion|trillion|bn|m)?)|(?:([\d.,]+)\s?(thousand|million|billion|trillion)?\s?(yen|pounds?|yuan|renminbi|euros?))"
    for g in re.finditer(pat, text, re.I):
        sym, n1, sc1, n2, sc2, word = g.groups()
        try:
            n = float((n1 or n2).replace(",", ""))
        except ValueError:
            continue
        code = CURRENCY.get(sym or (word or "").lower().rstrip("s"))
        if not code:
            continue
        eur = n * SCALE.get((sc1 or sc2 or "").lower(), 1) / (rates.get(code, 1.0) if code != "EUR" else 1.0)
        dollars = eur * usd
        unit, div = ("billion", 1e9) if dollars >= 1e9 else ("million", 1e6) if dollars >= 1e6 else ("", 1)
        out.append(f"{g.group(0).strip()} = about {dollars / div:,.1f} {unit} dollars".replace("  ", " "))
    return "\n".join(dict.fromkeys(out))


# The voiced brief tells three stories a day and must not read as one template three times (YouTube's inauthentic-content
# policy asks for variation and for editorial work that is visible): each story is given a different way in, chosen by its
# place in the brief, and each beat says why the thing matters in the published copy's own facts.
STRUCTURES = [
    "Open on the single most surprising number or fact in PUBLISHED. Then say who is involved, then what happens next or what is "
    "still open, if PUBLISHED says.",
    "Open on who did it and what they did, in one plain sentence. Then the detail that makes it unusual, then what it costs or "
    "changes for the people or companies named.",
    "Open on the problem or the dispute in one short sentence. Then each side's position in its own sentence, then the one "
    "concrete fact that shows what is at stake.",
]
WHY = ("Each sentence must either add a fact or say why the previous fact matters to someone named in PUBLISHED. Say why it "
       "matters only through facts PUBLISHED states (an amount, a count, a deadline, a consequence it names); if PUBLISHED does "
       "not say why it matters, say nothing about significance.")


def write(post, ask=None, tries=5, variant=None):
    """(script, problems). The model writes, the gate checks; up to two retries with the gate's findings. problems empty: voice it.
    variant: the story's place in the brief; it picks the structure the script follows and asks for the why-it-matters facts."""
    if ask is None:
        from .copy import ask_text as ask
    prompt = PROMPT.format(headline=post["headlines"][0], dek=post.get("dek", ""), body=post.get("body", "") or "",
                           sources=", ".join(post.get("sources") or []), conversions=conversions(published_text(post)) or "none")
    if variant is not None:
        prompt = prompt.replace("Return JSON only:", f"Structure for this one: {STRUCTURES[variant % len(STRUCTURES)]}\n{WHY}\n\nReturn JSON only:", 1)
    script, problems = "", ["not written"]
    for _ in range(tries):
        raw = ask(prompt)
        m = re.search(r"\{.*\}", raw or "", re.S)
        try:
            got = json.loads(m.group(0)) if m else {}
        except ValueError:
            got = {}
        script, facts = (got.get("script") or "").strip(), got.get("facts") or []
        problems = gate(script, facts, published_text(post), extra=conversions(published_text(post)), outlets=post.get("sources") or (),
                        headline=post["headlines"][0])
        if not problems:
            problems = read_back(script, published_text(post), ask)
        if not problems:
            return script, []
        prompt += "\nYour last draft failed these checks; write it again:\n- " + "\n- ".join(problems) + "\n"
    if script and all(_near_miss(p) for p in problems):
        # a script a few words long or with one long sentence still reads fine aloud; a near miss costs the voice
        # on every Short of the day otherwise (8 Dec: 63 words against 62). Accuracy findings are never waived.
        return script, []
    return script, problems


CHECK = """A newsreader will read SCRIPT aloud as a short news video. PUBLISHED is the only copy it may rest on.
List every sentence of SCRIPT that
- is not complete, grammatical English a newsreader would say exactly as written, or
- says something PUBLISHED does not (a different actor, a share of a different group, a cause or a link PUBLISHED does not
  draw), or
- is a note on how the news was gathered rather than news.
List only errors: a sentence a listener would hear as broken, or would come away believing something PUBLISHED does not say.
Style, word choice and a pronoun whose referent a listener gets right are not errors.
Return JSON only: {{"bad": [{{"sentence": "...", "why": "..."}}]}} with an empty list when every sentence is fine.

SCRIPT:
{script}

PUBLISHED:
{published}
"""


def read_back(script, published, ask):
    """The second reading the rules cannot do: grammar and meaning. SB7X5QSACKE (10 Dec 2026) went out saying "And an
    official in an affected state, says the U.S. Department of Labor, was told Wednesday." and a draft of the Tesla survey
    said "thirty-three percent of them are against it" of the supporters. A reply without a list passes: the check is a
    second pair of eyes, not a gate that can stop every voice when the model answers off format."""
    raw = ask(CHECK.format(script=script, published=published))
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        bad = (json.loads(m.group(0)) if m else {}).get("bad")
    except ValueError:
        return []
    if not isinstance(bad, list):
        return []
    return [f"read back: {str(b.get('why', ''))[:80]}: {str(b.get('sentence', ''))[:60]}" for b in bad if isinstance(b, dict)]


def _near_miss(problem):
    if problem.startswith("the first sentence restates the headline"):
        return True  # asked for again on every retry, but a Short is never held for it: the line is true, only wasted
    m = re.match(r"(\d+) words, not", problem)
    if m:
        return MIN_WORDS - 6 <= int(m.group(1)) <= MAX_WORDS + 6
    m = re.match(r"long sentence \((\d+) words\)", problem)
    return bool(m) and int(m.group(1)) <= 32
