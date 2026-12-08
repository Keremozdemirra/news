"""The claim on frame 0 of every Reel and Short (E067, 2026-11-30): one full sentence of 30 to 95 characters that
states what happened, with one highlighted word; the Short's title repeats it when it passes the title gate.

The model proposes; gate() decides. A hook passes only when:
  - it is a sentence of 4 to 14 words and 30 to 95 characters, with no "!" or "?";
  - every word, or its stem, is in the published headline or dek, and every number in it is there as written,
    so the hook can only restate the story, never add to it;
  - no hype word (SHOCKING, INSANE, EXPOSED, SECRET, YOU...);
  - a second read by the model finds it faithful: read alone, it suggests nothing the headline does not say.
Its highlighted word must be in it.
"""
import json
import re

from . import copy, spoken

HYPE = {"shocking", "insane", "exposed", "secret", "secrets", "unbelievable", "you", "your", "must", "huge", "massive",
        "chaos", "destroyed", "slams", "epic", "crazy", "breaking", "omg", "wow", "nobody", "everyone", "truth"}

PROMPT = """You write the first frame of a short news video. Use ONLY the words and facts in PUBLISHED.

1. CLAIM: one full sentence that states what happened: a named subject, a verb, and what it did or what it means,
   30 to 95 characters (best 30 to 50: then it is also the video's title), 4 to 14 words, taken from the headline,
   the summary and WHAT IT MEANS. When WHAT IT MEANS
   names an effect on prices, costs, jobs, customers or a market, the claim says that effect. True and plain: no hype, no question,
   no exclamation mark, no "not X but Y" and no "X, not Y". Example: "Thailand bans chemical exports to Myanmar's rare earth mines".
2. KEY: the one word of the CLAIM to highlight: its number, or the name it is about.
3. SHORT: the same claim as a complete sentence of 3 to 6 words and at most 45 characters, with the KEY in it.

Return JSON only: {{"claim": "...", "key": "...", "short": "..."}}

PUBLISHED:
Headline: {headline}
Summary: {dek}
What it means: {so_what}
"""

SHORT = [""]  # the last write()'s 3-6 word claim for the E124 test, or ""
CLAIM_CHARS, CLAIM_WORDS = (30, 95), (4, 14)  # E067, 2026-11-30: a full-sentence claim on frame 0, the title repeats it
FUNCTION = {"a", "an", "the", "to", "of", "in", "on", "for", "with", "by", "at", "and", "as", "from", "its", "it", "is",
            "are", "was", "were", "has", "have", "after", "over", "into", "than", "that", "this", "their", "his", "her"}


def _stem(w):
    return re.sub(r"(ing|ed|es|s)$", "", w.lower())


def names_only(hook, headline):
    """True for a hook that is only a name ("PALESTINIAN AUTHORITY"): no digit, and every word is capitalised
    somewhere in the headline past its first word, so the hook says who and not what happened. Kerem's phone
    numbers of 2026-11-29: that cover got 84 Reel views, the photo covers with an event got up to 131."""
    if re.search(r"\d", hook):
        return False
    tokens = re.findall(r"[A-Za-z0-9'$%.-]+", headline)[1:]
    proper = {t.strip(".,").lower() for t in tokens if t[:1].isupper()}
    words = [w.strip(".,").lower() for w in hook.split()]
    return bool(words) and all(w in proper for w in words)


def gate(claim, key, published, headline=""):
    problems = []
    words = claim.split()
    if headline and names_only(claim, headline):
        problems.append("the claim is only a name: say what happened (a verb, a number, or the thing that happened)")
    if not CLAIM_WORDS[0] <= len(words) <= CLAIM_WORDS[1]:
        problems.append(f"claim has {len(words)} words, not {CLAIM_WORDS[0]}-{CLAIM_WORDS[1]}")
    if not CLAIM_CHARS[0] <= len(claim) <= CLAIM_CHARS[1]:
        problems.append(f"claim has {len(claim)} characters, not {CLAIM_CHARS[0]}-{CLAIM_CHARS[1]}")
    if re.search(r"[!?]", claim):
        problems.append("claim has a question or an exclamation")
    if copy.NOT_BUT.search(claim) or copy.COMMA_NOT.search(claim):
        problems.append("claim is a contrast frame (not X but Y)")
    pub = published.lower()
    pub_stems = {_stem(w) for w in re.findall(r"[a-z0-9'%$.,-]+", pub)}
    for w in words:
        lw = re.sub(r"['’]s$", "", w.lower().strip(".,;:'\"’"))  # "Myanmar's" is the headline's "Myanmar"
        if lw in HYPE:
            problems.append(f"hype word: {w}")
        elif re.search(r"\d", lw):
            if lw not in pub:
                problems.append(f"number not in the published copy: {w}")
        elif lw and lw not in FUNCTION and _stem(lw) not in pub_stems and lw not in pub:
            problems.append(f"word not in the published copy: {w}")
    if key and key.lower() not in claim.lower():
        problems.append("the highlighted word is not in the claim")
    for name in spoken.names(claim):
        if re.sub(r"['’]s$", "", name).lower() not in pub:
            problems.append(f"name not in the published copy: {name}")
    return problems


FAITHFUL = """A news cover shows only this HOOK in huge letters. Read it alone, as a scroller would.
HEADLINE: {headline}
HOOK: {hook}
Does the HOOK, read without the headline, suggest anything the headline does not say (a different claim, a
stronger one, a comparison or an accusation the headline does not make)? Answer with one word: FAITHFUL or MISLEADING."""


def faithful(hook, headline, ask):
    """A second read by the model: a hook can use only the headline's words and still mislead ("ZELENSKYY COMPARES
    TRUMP" for a headline about comparing Trump calling Putin a friend to befriending Hitler)."""
    verdict = (ask(FAITHFUL.format(headline=headline, hook=hook)) or "").strip().upper()
    return verdict.startswith("FAITHFUL")


def write(post, ask, tries=3):
    """(claim, key, problems): the model writes, the gate checks, up to two retries with its findings."""
    means = (post.get("consequence") or post.get("so_what") or "").strip()
    published = f"{post['headlines'][0]} {post.get('dek', '')} {means}"
    prompt = PROMPT.format(headline=post["headlines"][0], dek=post.get("dek", ""), so_what=means or "(none)")
    claim, key, problems = "", "", ["not written"]
    for _ in range(tries):
        m = re.search(r"\{.*\}", ask(prompt) or "", re.S)
        try:
            got = json.loads(m.group(0)) if m else {}
        except ValueError:
            got = {}
        claim, key = (got.get("claim") or "").strip().rstrip("."), (got.get("key") or "").strip()
        short = (got.get("short") or "").strip().rstrip(".")
        # E124 variant B's short claim: kept only when it passes the same checks at its own length
        SHORT[0] = short if short and 3 <= len(short.split()) <= 6 and len(short) <= 45 and not [
            p for p in gate(short, key, published, post["headlines"][0]) if "words" not in p and "characters" not in p] else ""
        problems = gate(claim, key, published, post["headlines"][0])
        if not problems and not faithful(claim, f"{post['headlines'][0]}. {means}".strip(". "), ask):
            problems = ["the claim, read alone, suggests something the headline does not say: state what happened, "
                        "who did what, in the headline's own terms"]
        if not problems:
            return claim, key, []
        prompt += f"\nYour last answer ({claim!r}) failed these checks; write it again:\n- " + "\n- ".join(problems) + "\n"
    return claim, key, [f"{problems[0]} (last claim {claim!r})"] if problems else problems
