"""Big public events with deaths: war, disaster, accident and politics that four or more newsrooms report.

skip_topics keeps every story with a death word off the desk, so the strikes, quakes, crushes and bombings the whole press
led with never appeared (26 days to 28 Dec 2026: 83 such stories with four or more newsrooms). Kerem wants the big world
news covered. What stays out: crimes against private persons and their trials, suicide, sexual violence, and children as
victims of crime. A doubtful story stays out."""
import re

NEWSROOMS = 4

# an event of public life: war, disaster, accident, politics
PUBLIC = re.compile(
    r"\b(?:war|air ?strikes?|strikes?|drones?|(?<!heart )(?<!panic )attacks?|(?:artillery|military) fire|mers|nuclear|"
    r"missiles?|shelling|bombardment|offensive|ceasefire|invasion|troops|peacekeepers?|militants?|rebels|insurgents?|jihadists?|"
    r"hamas|hezbollah|houthis?|(?:russian|ukrainian|israeli|iranian|american|us) (?:strikes?|attacks?|fire|forces)|"
    r"(?:earth)?quakes?|floods?|flooding|storm|hurricane|typhoon|cyclone|tornado(?:es)?|wildfires?|bushfires?|landslides?|mudslides?|"
    r"avalanche|tsunami|volcano|eruption|heat ?wave|drought|famine|outbreak|epidemic|blizzard|monsoon|ebola|cholera|"
    r"(?:plane|jet|train|bus|ferry|boat|ship|helicopter|aircraft) (?:crash\w*|collision|disaster|sinks?|sinking|capsiz\w*|derail\w*)|"
    r"derail\w*|capsiz\w*|shipwreck|(?:building|bridge|dam|mine|roof|stadium) (?:collapse\w*|disaster)|collapsed? (?:building|bridge|mine)|"
    r"explosions?|blasts?|(?:factory|mine|hotel|market|hospital|home|tower|nightclub) (?:fire|blaze|blast|explosion)|"
    r"fire (?:at|in|engulfs|rips|tears)|stampede|(?:stadium|crowd) crush|crush (?:at|in|before)|terror\w*|suicide (?:bomb\w*|attack)|car bomb|bombing|"
    r"hostages?|massacre|elections?|polls?|protests?|protesters|riots?|clashes|coup|assassinat\w*|diplomats|"
    r"parliament|government|security forces|border (?:killing|clash\w*|fire))\b", re.I)

# never, whatever else the story says
NEVER = re.compile(
    r"\b(?:suicide(?![ -](?:bomb\w*|attack\w*|vest|car|truck|blast))|self[- ]harm|took (?:his|her) own life|overdose\w*|"
    r"rape[sd]?|raping|rapists?|sexual\w*|sex (?:abuse|offen\w+|crimes?|traffick\w+)|molest\w*|paedophil\w*|pedophil\w*|epstein|"
    r"domestic (?:violence|abuse)|femicide|husband|wife|girlfriend|boyfriend|ex-partner|stepfather|stepmother)\b", re.I)

_CHILD = re.compile(r"\b(?:child|children|kids?|boys?|girls?|teen\w*|pupils?|students?|schools?|schoolchildren|baby|babies|infants?|"
                    r"toddlers?|daughter|son|\d{1,2}-year-old)\b", re.I)
_VIOLENCE = re.compile(r"\b(?:shoot\w*|shot|gunm[ae]n|stab\w*|murder\w*|abus\w+|kidnap\w*|abduct\w*|attacker|killer|assault\w*)\b", re.I)

# a crime against a private person, or the court case about one
_CRIME = re.compile(
    r"\b(?:murder\w*|homicide|manslaughter|stabb\w*|stabbing|shootings?|shot dead|gunm[ae]n|killer|kidnap\w*|abduct\w*|body (?:was )?found|"
    r"found dead|robbery|burglar\w*|road rage|trial|jury|sentenced|convicted|pleads?|pleaded|charged|arraigned|indicted|lawsuit)\b", re.I)
# what makes violence a matter of war or politics, not of private persons
_POLITICAL = re.compile(
    r"\b(?:war|terror\w*|militants?|rebels|insurgents?|jihadists?|boko haram|islamic state|al[- ]shabaab|hamas|hezbollah|houthis?|"
    r"army|military|troops|soldiers|air ?strikes?|missiles?|drones?|peacekeepers?|protests?|protesters|election\w*|assassinat\w*|coup|"
    r"border)\b", re.I)

_WORDS = {"two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
          "eleven": "11", "twelve": "12"}


def event(headline, dek="", newsrooms=0, context=""):
    """True for a public event of war, disaster, accident or politics that NEWSROOMS or more report and that none of the
    exclusions touches. `context` is the lead's own title and summary: it can only keep a story out, never let it in."""
    said = f"{headline or ''}. {dek or ''}"
    every = f"{said} {context or ''}"
    if newsrooms < NEWSROOMS or not PUBLIC.search(said) or NEVER.search(every):
        return False
    if _CHILD.search(said) and _VIOLENCE.search(every):
        return False
    return not (_CRIME.search(said) and not _POLITICAL.search(every))


def newsroom_texts(story):
    """{newsroom: its own titles and summaries} of a story in the writer's hands (feed sections of one outlet are one)."""
    from . import desk
    rooms = {}
    for r in [{"outlet": story.get("source", ""), "title": story.get("title", ""), "summary": story.get("summary", "")},
              *(story.get("reports") or [])]:
        name = desk.outlet(r.get("outlet") or "")
        if name and name not in desk.CONFIG["not_sources"]:
            rooms[name] = f"{rooms.get(name, '')} {r.get('title', '')} {r.get('summary', '')}"
    return rooms


def grave_event(story, headline=""):
    """True when this story is such an event and carries a death word, so its wording is held to the stricter rule."""
    from . import desk
    head_ = headline or story.get("title", "")
    said = f"{story.get('title', '')} {story.get('summary', '')}"
    return bool(desk.SKIP.search(f"{head_} {said}")) and event(head_, "", len(newsroom_texts(story)), said)


def unconfirmed_numbers(text, rooms):
    """The numbers of `text` that fewer than two of the newsrooms' own texts give. rooms: {newsroom: its titles and summaries}."""
    from . import copy

    def numbers(t):
        t = re.sub(r"\b(" + "|".join(_WORDS) + r")\b", lambda m: _WORDS[m.group(1).lower()], t or "", flags=re.I)
        return copy._numbers(t)
    have = [numbers(t) for t in rooms.values()]
    return sorted(n for n in numbers(text) if sum(n in h for h in have) < 2)
