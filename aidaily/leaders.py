"""The person who stands for a company when a story about the company has no photo of its own.

A story about Anthropic has no subject photo on Wikimedia Commons (no premises, no product), so it was held for "no photo"
(2026-12-01: 20 holds, three of them the day's top AI stories). The company's chief executive is a licensed, reusable
photo of the company. The list is explicit: a company is mapped to one named person and nobody is guessed from a text.
Each entry carries the role the person search uses to tell the right namesake apart, and the date the pairing was
checked; a change of chief executive is a change here and nowhere else.

Rules (for_story):
  - the headline names exactly one listed company; two companies in one headline is two stories' worth of faces, none shown;
  - the story is not critical (a lawsuit, fraud, layoffs, a death): a face beside "sues" reads as an accusation of the person,
    the same rule that keeps a logo off such a story (photometa.critical);
  - the story does not already name a person: that person's own photo is the one the card shows.
The card never names the leader or quotes them: the photo is an archive photo like every other, and the post record
carries `leader` so the audit can tell a leader's photo from a photo of a named person.
"""
import re

# company name as the writer spells it -> (person, role words for the Commons person search, date the pairing was checked)
LEADERS = {
    "anthropic": ("Dario Amodei", "chief executive CEO Anthropic", "2026-12-01"),
    # a role string, not None: with none, any Sam Altman on Commons matched (audit 2026-12-02)
    "openai": ("Sam Altman", "chief executive CEO OpenAI", "2026-12-01"),
    # Huang resigned on 12 Nov 2026 and the board reinstated him as CEO on 23 Nov 2026 (Nvidia 8-K of 23 Nov). A
    # pairing is checked against the company's latest filing, not the first one found.
    "nvidia": ("Jensen Huang", "chief executive CEO Nvidia", "2026-12-02"),
}


def _named(headline):
    low = (headline or "").lower()
    return [k for k in LEADERS if re.search(rf"\b{re.escape(k)}\b", low)]


def for_story(story):
    """(person, role) of the leader who may stand for the story's company, or ("", "")."""
    from . import entities, photometa
    title = story.get("headline") or story.get("title") or ""
    # the headline and, when the story has one, its dek: "firms tied to Alice Huang" may sit in either
    text = ". ".join(x for x in (title, story.get("dek") or story.get("summary") or "") if x)
    # bad news (photometa.negative: a lawsuit, a probe, a breach, a fine, an arrest, a recall, layoffs, a death ...) never
    # carries a face: beside "faces FTC probe" it reads as an accusation of the person
    if story.get("person") or photometa.negative(text.lower()):
        return "", ""
    named = _named(title)
    company = (story.get("company") or "").lower()
    if len(named) != 1 or (company and company not in LEADERS and company != named[0]):
        return "", ""
    person, role, _ = LEADERS[named[0]]
    # owner, 8 Dec 2026: a face goes on a cover only for a person whose full name the headline or dek holds. The leader of a
    # company the story names is no longer a stand-in: the company's premises and place pictures come instead.
    if not entities.phrase_in(person, text):
        return "", ""
    # someone else with the leader's surname in the story, before it ("Alice Huang"), after it ("Huang Wei") or as the
    # son ("Donald Trump Jr."): the leader's face would be read as theirs (2 Dec 2026, Jensen Huang's photo over "firms
    # tied to Alice Huang"). "Nvidia's Huang", "CEO Huang" and "Nvidia Huang" point at the leader and pass.
    first, last, _suffix = entities.split_name(person)
    if entities.namesake(first, last, text, name_words=person.split() + [named[0]]):
        return "", ""
    return person, role


def alt_text(person, company):
    """The photo's alt text: who it shows and that it is an archive photo of them, never a statement by them."""
    return f"Archive photo of {person}, chief executive of {company}"


# a body a hundred countries have: its bare name picks whichever one Commons shows first (Connecticut's Supreme Court for
# Thailand's, 28 December). The story's own is asked by its full name, as the venue.
GENERIC_BODY = re.compile(r"(?:the )?(?:(?:supreme|constitutional|high|district|appeals?) court|court of appeals?|senate|"
                          r"parliament|congress|national assembly|cabinet|government|police|central bank|finance ministry|"
                          r"election(?:s)? commission|electoral commission)", re.I)


def more_subjects(story, head_, co):
    """[(tag, subject, leader)] to try after the story's own person, company and place found no photo, widest first:
    every other organisation the story names (its `orgs`, which the writer took from the source), every other listed
    person the headline names, and last the company's leader. `subject` is what entities.fresh_photo takes; `leader` is
    the (person, company) pair when the photo is the leader's, else None. Nobody is looked up who the story does not
    name, apart from the explicit leader of the one company the headline names."""
    from . import feedlayouts as FL
    named = f"{head_} {story.get('dek') or story.get('summary') or ''}".lower()
    out, seen = [], {(co or "").lower(), (story.get("venue") or "").lower()}
    orgs = []
    for org in story.get("orgs") or []:
        key = (org or "").lower().strip()
        if key and key not in seen and not GENERIC_BODY.fullmatch(key) and re.search(rf"\b{re.escape(key)}\b", named):
            seen.add(key)
            orgs.append((org, key))
    # several organisations named in the dek and none in the headline are a list, not a subject: TikTok's head office stood for a
    # story on children's use of ten platforms (10 Dec 2026). One organisation, or one the headline names, still stands for it.
    if len(orgs) >= 2 and not any(re.search(rf"\b{re.escape(k)}\b", head_.lower()) for _, k in orgs):
        orgs = []
    out += [("company", (org, False), None) for org, _ in orgs]
    own = (story.get("person") or "").lower()
    for name, role in FL.people_named(story):
        if name.lower() != own:
            out.append(("person", (name, True, role), None))
    person, role = for_story(story)
    if person:
        company = next(k for k in LEADERS if LEADERS[k][0] == person)
        out.append(("person", (person, True, role), (person, company.title() if company != "openai" else "OpenAI")))
    return out
