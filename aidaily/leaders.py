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
    "openai": ("Sam Altman", None, "2026-12-01"),
    # Nvidia has no entry: Jensen Huang resigned as president, chief executive and director on 12 Nov 2026 (8-K exhibit
    # of that date) and Colette Kress is interim CEO. The table said "checked 2026-12-01" and three articles called him
    # CEO. A pairing is added only from the company's own filing or leadership page, read on the date written here.
}


def _named(headline):
    low = (headline or "").lower()
    return [k for k in LEADERS if re.search(rf"\b{re.escape(k)}\b", low)]


TITLES = {"ceo", "chief", "president", "chairman", "chairwoman", "chair", "founder", "boss", "executive", "mr", "ms", "mrs",
          "dr", "sir", "dame", "billionaire", "cfo", "coo", "cto"}


def for_story(story):
    """(person, role) of the leader who may stand for the story's company, or ("", "")."""
    from . import photometa
    title = story.get("headline") or story.get("title") or ""
    if story.get("person") or photometa.critical(title.lower()):
        return "", ""
    named = _named(title)
    company = (story.get("company") or "").lower()
    if len(named) != 1 or (company and company not in LEADERS and company != named[0]):
        return "", ""
    person, role, _ = LEADERS[named[0]]
    # someone else with the leader's surname in the headline: the leader's face would be read as theirs (2 Dec 2026,
    # Jensen Huang's photo over "firms tied to Alice Huang")
    first, last = person.split()[0], person.split()[-1]
    for m in re.finditer(rf"\b([A-Z][\w'’-]+)\s+{re.escape(last)}\b", title):
        word = m.group(1)
        # "Nvidia's Huang", "CEO Huang", "Nvidia Huang" all point at the leader; only a given name names someone else
        if word == first or re.search(r"['’]s?$", word) or word.lower() in TITLES or word.lower() == named[0]:
            continue
        return "", ""
    return person, role


def alt_text(person, company):
    """The photo's alt text: who it shows and that it is an archive photo of them, never a statement by them."""
    return f"Archive photo of {person}, chief executive of {company}"


def more_subjects(story, head_, co):
    """[(tag, subject, leader)] to try after the story's own person, company and place found no photo, widest first:
    every other organisation the story names (its `orgs`, which the writer took from the source), every other listed
    person the headline names, and last the company's leader. `subject` is what entities.fresh_photo takes; `leader` is
    the (person, company) pair when the photo is the leader's, else None. Nobody is looked up who the story does not
    name, apart from the explicit leader of the one company the headline names."""
    from . import feedlayouts as FL
    named = f"{head_} {story.get('dek') or story.get('summary') or ''}".lower()
    out, seen = [], {(co or "").lower(), (story.get("venue") or "").lower()}
    for org in story.get("orgs") or []:
        key = (org or "").lower().strip()
        if key and key not in seen and re.search(rf"\b{re.escape(key)}\b", named):
            seen.add(key)
            out.append(("company", (org, False), None))
    own = (story.get("person") or "").lower()
    for name, role in FL.people_named(story):
        if name.lower() != own:
            out.append(("person", (name, True, role), None))
    person, role = for_story(story)
    if person:
        company = next(k for k in LEADERS if LEADERS[k][0] == person)
        out.append(("person", (person, True, role), (person, company.title() if company != "openai" else "OpenAI")))
    return out
