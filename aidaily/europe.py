"""The Europe business lane (E098): one article a day about a European company or institution, tagged #europe, so its
reach can be compared with the other tags over four weeks (success: 30 days run, views per tag compared).

How it fits the desk: nothing new is written. At europe_hour (UTC) the first run looks at the articles the desk has
published today and takes the highest-scoring one whose subject is European and that stands on its own:
two or more newsrooms, or one primary source (the ECB, the Commission, the Bank of England). That article is marked
region "europe". From then on it is listed on /europe/ with its own feed, Telegram carries it with #europe whatever its
section, and insights compares the "series" dimension (europe against the rest). No article qualifies: the day is
skipped and written down as skipped, never filled.

Until the day's pick is made, Telegram holds the articles that could be picked, so the pick is not already on the
channel without its tag. Telegram's later slots take every article that was not picked.

Switch: desk.json growth.europe_lane (off by default); the hour is desk.json europe_hour.
"""
import re
from datetime import timedelta

from . import desk

KEEP_DAYS = 90
DEFAULT_HOUR = 14

# Institutions: the headline names them as the actor or the subject.
INSTITUTIONS = re.compile(
    r"\b(ECB|European Central Bank|Lagarde|European Commission|EU Commission|European Parliament|European Council|"
    r"European Union|EU|Eurostat|Bundesbank|Bank of England|Banque de France|Bank of Italy|Banco de Espa[nñ]a|"
    r"[Ee]uro ?zone|[Ee]uro area|Brussels|Bundestag|German|Germany)\b")
# Companies headquartered in Europe that the desk is likely to cover; whole words, case-sensitive.
COMPANIES = (
    "SAP", "Siemens", "Volkswagen", "Mercedes-Benz", "BMW", "Porsche", "Audi", "Allianz", "Deutsche Bank", "Commerzbank", "BASF", "Bayer",
    "Adidas", "Deutsche Telekom", "Deutsche Post", "DHL", "Lufthansa", "Airbus", "Infineon", "Munich Re", "Rheinmetall", "Zalando", "Henkel",
    "Siemens Energy", "Siemens Healthineers", "Merck KGaA", "Bosch", "ThyssenKrupp", "Thyssenkrupp", "Hapag-Lloyd", "Delivery Hero",
    "HSBC", "Barclays", "Lloyds", "NatWest", "Unilever", "AstraZeneca", "GSK", "Diageo", "Rolls-Royce", "BAE Systems", "Vodafone", "Tesco",
    "Standard Chartered", "Glencore", "Rio Tinto", "Arm Holdings", "Ryanair", "easyJet", "British Airways", "Aviva", "BP",
    "Nestle", "Nestlé", "Novartis", "Roche", "UBS", "Credit Suisse", "Zurich Insurance", "Swiss Re", "ABB", "Richemont", "Holcim",
    "ASML", "Philips", "Heineken", "Ahold Delhaize", "ING", "Prosus", "Adyen", "NXP", "Stellantis", "Renault", "Peugeot", "Michelin", "Safran",
    "Thales", "TotalEnergies", "LVMH", "Kering", "Hermès", "Dior", "L'Oréal", "Sanofi", "BNP Paribas", "Société Générale", "Societe Generale",
    "Crédit Agricole", "Credit Agricole", "AXA", "Capgemini", "Danone", "Pernod Ricard", "Schneider Electric", "Mistral AI",
    "Santander", "BBVA", "CaixaBank", "Inditex", "Iberdrola", "Telefónica", "Repsol", "Enel", "Ferrari", "UniCredit", "Intesa Sanpaolo",
    "Generali", "Pirelli", "Novo Nordisk", "Maersk", "Carlsberg", "Vestas", "Ørsted", "Equinor", "Telenor", "Ericsson", "Nokia", "Volvo",
    "Atlas Copco", "Spotify", "H&M", "Klarna", "Electrolux", "Saab", "Neste", "Fortum", "Ikea", "IKEA", "Aldi", "Lidl", "Revolut", "Monzo",
    "Northvolt", "Nordea", "Danske Bank", "Raiffeisen")
COMPANY = re.compile(r"(?<![\w-])(" + "|".join(re.escape(c) for c in sorted(COMPANIES, key=len, reverse=True)) + r")(?![\w-])")
# The institution's own host: one such link makes a single report a primary source.
PRIMARY_HOSTS = ("ecb.europa.eu", "ec.europa.eu", "europa.eu", "bankofengland.co.uk", "bundesbank.de", "destatis.de")
SKIP_TOPICS = ("Sport", "Culture")


def enabled():
    return desk.growth("europe_lane")


def hour():
    return int(desk.CONFIG.get("europe_hour", DEFAULT_HOUR))


def _head(post):
    return (post.get("headlines") or [""])[0]


def subject(post):
    """The European company or institution the headline (or the extracted company) is about, or ""."""
    if post.get("topic") in SKIP_TOPICS:
        return ""
    for text in (_head(post), post.get("company") or ""):
        m = INSTITUTIONS.search(text) or COMPANY.search(text)
        if m:
            return m.group(1)
    return ""


def basis(post):
    """Why the article stands on its own: "primary: <host>" or "N newsrooms", or ""."""
    urls = [u for u in (post.get("source_urls") or []) + (post.get("links") or []) + (post.get("urls") or []) if u]
    for host in PRIMARY_HOSTS:
        if any(re.match(rf"https?://([\w-]+\.)*{re.escape(host)}(/|$)", u) for u in urls):
            return f"primary: {host}"
    names = {n for n in (post.get("sources") or []) if n}
    return f"{len(names)} newsrooms" if len(names) >= 2 else ""


def candidate(post):
    """{"subject", "basis"} when the article could be the day's Europe pick, else None."""
    s, b = subject(post), basis(post)
    return {"subject": s, "basis": b} if s and b else None


def _today():
    return f"{desk.now():%Y-%m-%d}"


def _state():
    return desk._load(desk.STATE / "europe.json", {"days": {}})


def decided(day=None):
    return (day or _today()) in _state().get("days", {})


def hold(post, name):
    """Why Telegram keeps this article back for now, or "": it could be the day's pick and the pick is not made yet."""
    if name != "telegram" or not enabled() or desk.now().hour >= hour() or decided():
        return ""
    return f"held for the Europe lane's pick at {hour():02d}:00 UTC" if candidate(post) else ""


def _published_today(post):
    stamp = desk._stamp(post.get("published", ""))
    return bool(stamp) and f"{stamp:%Y-%m-%d}" == _today()


def decide():
    """Once a day, at or after europe_hour: mark the day's pick. Returns the day's record ({"post": id or None, ...}), or
    None when the lane is off, it is too early or the day was decided already."""
    if not enabled() or desk.now().hour < hour() or decided():
        return None
    rows = [(p, path, c) for p, path in desk.posts()
            if p.get("status") in ("published", "web") and not p.get("kind") and not p.get("retracted") and p.get("headlines")
            and _published_today(p) and (c := candidate(p))]
    state = _state()
    days = state.setdefault("days", {})
    if not rows:
        record = {"post": None, "reason": "no European story with two newsrooms or a primary source today"}
    else:
        post, path, c = max(rows, key=lambda r: (r[0].get("score") or 0, r[0].get("published") or ""))
        post["region"] = "europe"
        desk._save(path, post)
        record = {"post": post["id"], "headline": _head(post), "score": post.get("score") or 0, **c,
                  "considered": len(rows)}
    days[_today()] = record
    cut = f"{desk.now() - timedelta(days=KEEP_DAYS):%Y-%m-%d}"
    state["days"] = {d: r for d, r in sorted(days.items()) if d >= cut}
    desk._save(desk.STATE / "europe.json", state)
    print(f"europe: {record.get('headline') or 'skipped, ' + record['reason']}")
    return record


def rows(posts):
    """The articles marked for the lane, newest first (the /europe/ page and feed)."""
    return [p for p in posts if p.get("region") == "europe"]
