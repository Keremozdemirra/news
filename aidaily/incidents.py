"""Acts between states that reach the social bar on two newsrooms. An armed incident between two states that are not at war: a shoot-down, a missile or aircraft in another country's airspace, a
seizure at sea, fire across a border. Such a story has no death toll and often only two newsrooms, so its score stayed under the
social bar: the Russian cruise missile over Finland (23 Dec 2026) reached the website at 8.2 and, when Putin admitted it, at 8.0."""
import re

STATES = {
    "russia": r"Russian?s?|Kremlin|Putin", "ukraine": r"Ukraine|Ukrainians?", "china": r"China|Chinese", "taiwan": r"Taiwan(?:ese)?",
    "us": r"US|U\.S\.|American?", "iran": r"Iran(?:ian)?", "israel": r"Israeli?", "lebanon": r"Lebanon|Lebanese",
    "palestine": r"Palestinians?|Gaza", "syria": r"Syrian?", "north korea": r"North Korean?", "south korea": r"South Korean?",
    "japan": r"Japan(?:ese)?", "india": r"India(?:n)?", "pakistan": r"Pakistani?", "poland": r"Poland|Polish", "finland": r"Finland|Finnish",
    "estonia": r"Estonian?", "latvia": r"Latvian?", "lithuania": r"Lithuanian?", "romania": r"Romanian?", "norway": r"Norway|Norwegian",
    "sweden": r"Sweden|Swedish", "germany": r"Germany|German", "britain": r"UK|Britain|British", "france": r"France|French",
    "turkey": r"Turkey|Turkish", "greece": r"Greece|Greek", "philippines": r"Philippines?|Filipino", "vietnam": r"Vietnam(?:ese)?",
    "venezuela": r"Venezuelan?", "colombia": r"Colombian?", "cuba": r"Cuban?", "mexico": r"Mexico|Mexican", "canada": r"Canada|Canadian",
    "saudi arabia": r"Saudi(?: Arabia)?", "yemen": r"Yemen|Houthis?", "armenia": r"Armenian?", "azerbaijan": r"Azerbaijan(?:i)?",
    "thailand": r"Thai(?:land)?", "cambodia": r"Cambodian?", "nato": r"NATO",
}
STATES = {k: re.compile(rf"\b(?:{v})\b") for k, v in STATES.items()}
# pairs whose fighting is daily news already: an incident between them alone is not lifted
AT_WAR = ({"russia", "ukraine"}, {"israel", "lebanon"}, {"israel", "palestine"}, {"israel", "yemen"}, {"us", "iran"}, {"israel", "iran"})

ACT = re.compile(
    r"\b(?:shoots? down|shot down|downs? (?:a|an) |downed|stray(?:s|ed)? (?:into|over)|violat\w+ .{0,30}(?:airspace|waters|border)|"
    r"(?:airspace|border|plane|aircraft|jet) violation|incursion|(?:flew|flies|crossed) (?:into|over) .{0,30}(?:airspace|territory)|"
    r"seiz\w+ .{0,40}(?:ship|tanker|vessel|boat|crew|sailors|soldiers|troops)|(?:open(?:s|ed)?|exchange[sd]?) fire|fire[sd] (?:on|at) |"
    r"(?:cruise|ballistic)?\s?missile .{0,20}(?:strayed|crossed|hit|landed)|invad\w+|warplanes? .{0,30}(?:airspace|intercept\w*))", re.I)
# not an incident between states: sightings, cyber, sport, markets and courts use the same words
NOT = re.compile(r"\b(?:sightings?|spotted|cyber\w*|hack\w*|match|cup|league|shares|stocks|assets?|court|drill|exercises?|movie|film)\b", re.I)


def incident(headline):
    """True when the headline reports an act of this kind and names two states that are not simply at war with each other."""
    if not ACT.search(headline) or NOT.search(headline):
        return False
    named = {k for k, rx in STATES.items() if rx.search(headline)}
    return len(named) >= 2 and not any(named <= pair for pair in AT_WAR)


# A rupture is new each time, so it counts for states already in conflict too. More states than above: kept apart, so the
# list of armed incidents does not widen with it.
DIPLOMACY = dict(STATES, **{k: re.compile(rf"\b(?:{v})\b") for k, v in {
    "sudan": r"Sudan(?:ese)?", "ethiopia": r"Ethiopian?", "somalia": r"Somalia|Somali", "uae": r"UAE|Emirati", "egypt": r"Egypt(?:ian)?",
    "jordan": r"Jordan(?:ian)?", "iraq": r"Iraqi?", "qatar": r"Qatari?", "morocco": r"Morocc(?:o|an)", "algeria": r"Algerian?",
    "argentina": r"Argentina|Argentine", "chile": r"Chile(?:an)?", "brazil": r"Brazil(?:ian)?", "peru": r"Peru(?:vian)?",
    "ecuador": r"Ecuador(?:ian)?", "bolivia": r"Bolivian?", "nicaragua": r"Nicaraguan?", "honduras": r"Hondura(?:s|n)",
    "spain": r"Spain|Spanish", "italy": r"Italy|Italian", "netherlands": r"Netherlands|Dutch", "belarus": r"Belarus(?:ian)?",
    "serbia": r"Serbian?", "kosovo": r"Kosov(?:o|an)", "mali": r"Mali(?:an)?", "niger": r"Niger", "rwanda": r"Rwandan?",
    "congo": r"Congo(?:lese)?", "south africa": r"South Africa(?:n)?",
}.items()})
BREAK = re.compile(
    r"\b(?:(?:cuts?(?: off)?|breaks?(?: off)?|sever(?:s|ed)?|suspend(?:s|ed)?|br[oe]ke(?: off)?) (?:all |its |formal |official )?"
    r"(?:(?:diplomatic )(?:ties|relations)|relations\b|ties with)|"
    r"(?:close[sd]?|shut(?:s|ting)?(?: down)?) (?:its |the )?(?:\w+ )?embassy|"
    r"expel(?:s|led)? (?:the )?(?:[\w.]+(?:'s)? )?ambassador)", re.I)
# said, not done, or looking back
NOT_YET = re.compile(r"\b(?:may|might|could|would|consider\w*|threat\w*|warns?|weighs?|mulls?|urges?|calls? (?:on|for)|demands?|to (?:cut|sever|break|"
                     r"suspend|close|shut|expel)|anniversary|years? (?:after|since|ago)|temporar\w+|for the day|security)\b", re.I)


def rupture(headline):
    """True when a state breaks off relations with another, closes an embassy or expels the ambassador."""
    if not BREAK.search(headline) or NOT_YET.search(headline):
        return False
    return len({k for k, rx in DIPLOMACY.items() if rx.search(headline)}) >= 2


def lift(made, rooms, bar):
    """A two-newsroom incident or diplomatic rupture is scored up to the social bar, never past it; every gate after that is the same as for any story.
    made: the written story, {"headline", "score"}; rooms: how many real newsrooms report it."""
    head_ = made.get("headline", "")
    if rooms >= 2 and (incident(head_) or rupture(head_)) and 0 < (made.get("score") or 0) < bar:
        made["score"] = bar
        return True
    return False
