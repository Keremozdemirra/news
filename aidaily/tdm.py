"""Publishers' machine-readable text-and-data-mining reservations (TDMRep), and what the desk does with them.

Decision 2026-11-30 (legal pass, D2): a reservation under § 44b(3) UrhG / Art. 4(3) Directive (EU) 2019/790 is honoured as
"do not reuse text from this source". A reserved domain's feed items are dropped before ranking: matching their headlines
to other newsrooms' would itself be automated analysis of their text. Nothing of theirs reaches the writer, the checks,
the provenance quotes, the source diff or the sourcewatch fingerprint. An article already published keeps its link.

TDMRep (W3C Community Group final report, 10 May 2024, https://www.w3.org/community/reports/tdmrep/CG-FINAL-tdmrep-20240510/)
declares a reservation three ways, all read here:
  - the HTTP header `tdm-reservation: 1` on a page;
  - the HTML `<meta name="tdm-reservation" content="1">`;
  - `/.well-known/tdmrep.json`, an array of rules {"location": pattern, "tdm-reservation": 0|1, "tdm-policy": url}.
A rule reserving any location reserves the whole domain here: the desk cannot tell which of a newsroom's paths a later
article sits under, and the conservative reading is the safe one.

Each domain is checked at most once every RECHECK_DAYS days by the nightly sourcewatch run, and a page that sourcewatch
fetches is read for the header and the meta tag on the way. The result, reserved or not, sits in state/tdm.json with how
it was declared and when; every newly reserved domain is printed to the run's log.

Fail closed (WP9, 2026-12-02): a domain whose reservation could not be read (a 403 to scripts, a timeout: wsj.com,
economist.com, theinformation.com on 2026-11-30) is treated as reserved until a later check reads it. The desk's own
policy is "do not reuse text from a source that reserves"; for a domain that refuses the check the desk cannot know, and
the paywalled publishers are where a reservation is most likely. Official sources are the exception (OFFICIAL): a
regulator, statistics office, court or central bank publishes for reuse and its 403 to a script says nothing about
reservation. A domain that was read and is not reserved is unaffected.
"""
import json
import re
import urllib.error
import urllib.request
from datetime import timedelta
from urllib.parse import urlsplit

from . import desk, feeds

RECHECK_DAYS = 7
RECHECK_UNREADABLE_DAYS = 1  # a domain that refused the check (most newsrooms answer a script with 403) is tried each night
# Public-sector and intergovernmental publishers: excused from fail-closed when their reservation cannot be read. A match is
# the domain itself or any subdomain. Company press rooms are not listed: a company's own newsroom is not a feed here.
OFFICIAL = frozenset({
    "sec.gov", "federalreserve.gov", "bls.gov", "bea.gov", "treasury.gov", "census.gov", "supremecourt.gov",
    "ecb.europa.eu", "ec.europa.eu", "europa.eu", "curia.europa.eu", "eur-lex.europa.eu", "eurostat.ec.europa.eu",
    "bankofengland.co.uk", "ons.gov.uk", "gov.uk", "supremecourt.uk", "rba.gov.au", "abs.gov.au", "boj.or.jp", "stat.go.jp",
    "bankofcanada.ca", "statcan.gc.ca", "bundesbank.de", "destatis.de", "bundesgerichtshof.de", "bundesverfassungsgericht.de",
    "imf.org", "worldbank.org", "oecd.org", "bis.org", "un.org", "wto.org",
})
META = re.compile(r"""<meta\b(?=[^>]*\bname=["']tdm-reservation["'])(?=[^>]*\bcontent=["']\s*1\s*["'])[^>]*>""", re.I)


def domain(url):
    """The host an item or page sits on, without "www.": the key reservations are kept under."""
    host = urlsplit(url or "").netloc.lower().split("@")[-1].split(":")[0]
    return host.removeprefix("www.")


def path():
    return desk.STATE / "tdm.json"


def load():
    return desk._load(path(), {})


def unreadable_domains(state=None):
    """{domain} whose reservation could not be read on the last check (refused or unreachable). Official sources are
    included here (they are still retried each night); reserved_domains() is where the allowlist applies."""
    state = load() if state is None else state
    return {d for d, r in state.items() if not r.get("reserved") and r.get("readable") is False}


def is_official(d):
    """True for a domain (or a subdomain of one) on the OFFICIAL allowlist."""
    parts = (d or "").split(".")
    return any(".".join(parts[i:]) in OFFICIAL for i in range(len(parts) - 1))


def declared_domains(state=None):
    """{domain} on record as reserved because a page, header or rules file said so."""
    state = load() if state is None else state
    return {d for d, r in state.items() if r.get("reserved")}


def reserved_domains(state=None):
    """{domain} the desk treats as reserved: every declared one, plus (fail closed) every domain whose reservation could
    not be read, unless it is an official source. A domain with no record yet is not in this set: the nightly sourcewatch
    run records each feed and linked domain, see unchecked()."""
    state = load() if state is None else state
    return declared_domains(state) | {d for d in unreadable_domains(state) if not is_official(d)}


def unchecked(domains, state=None):
    """{domain} among `domains` with no record in state/tdm.json at all: not yet read, so neither known reserved nor known open."""
    state = load() if state is None else state
    return {d for d in domains if d and d not in state}


def is_reserved(url, domains=None):
    """True when the URL's domain, or a parent of it, is on record as reserved (news.example.com under example.com)."""
    d = domain(url)
    if not d:
        return False
    domains = reserved_domains() if domains is None else domains
    parts = d.split(".")
    return any(".".join(parts[i:]) in domains for i in range(len(parts) - 1))


def from_page(html_text, headers=None):
    """How a fetched page declares a reservation: "header", "meta" or ""."""
    for k, v in (headers or {}).items():
        if k.lower() == "tdm-reservation" and str(v).strip() == "1":
            return "header"
    if html_text and META.search(html_text[:200_000]):
        return "meta"
    return ""


def from_rules(raw):
    """True when a tdmrep.json body holds any rule with tdm-reservation 1. A body that is not a JSON array is no rule."""
    try:
        rules = json.loads(raw)
    except (ValueError, TypeError):
        return False
    if not isinstance(rules, list):
        return False
    return any(isinstance(r, dict) and str(r.get("tdm-reservation", "")).strip() == "1" for r in rules)


def fetch(url, timeout=15):
    """(status, headers, body) of a GET; an error answer (403, 404) keeps its status and headers, since a refusal can still
    carry the reservation header. (0, {}, "") when nothing answered."""
    req = urllib.request.Request(url, headers={"User-Agent": feeds.UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=feeds.CTX) as r:
            return r.status, dict(r.headers.items()), r.read(400_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()) if e.headers else {}, ""
    except Exception:  # noqa: BLE001
        return 0, {}, ""


def check(d, get=fetch):
    """(how, readable) for domain `d`: how is "tdmrep.json", "header", "meta" or "" for none found; readable is False when
    neither the rules file nor the home page answered with a page (a 403 to scripts, a timeout), so "" means "unknown"."""
    status, headers, body = get(f"https://{d}/.well-known/tdmrep.json")
    if status == 200 and from_rules(body):
        return "tdmrep.json", True
    if from_page("", headers):
        return "header", True
    file_read = status in (200, 404, 410)
    status, headers, body = get(f"https://{d}/")
    how = from_page(body if status == 200 else "", headers)
    return how, bool(how) or file_read or status == 200


def record(state, d, how, t, log=print, readable=True):
    """Write one domain's result into `state`; log a domain the first time it is found reserved."""
    was = state.get(d, {})
    if not how and not readable and was.get("reserved"):
        # an unreadable re-check proves nothing against a reservation the domain declared: keep it (this also stops an
        # official source that once declared one from slipping back to open through the allowlist)
        state[d] = dict(was, readable=False, checked=t.isoformat(timespec="seconds"))
        log(f"tdm: {d} could not be read this time; it stays treated as reserved")
        return
    state[d] = {"reserved": bool(how), "how": how, "readable": readable, "checked": t.isoformat(timespec="seconds")}
    if how and not was.get("reserved"):
        log(f"tdm: {d} reserves text and data mining ({how}); its feed items are left out and its pages are not read")
    if not how and was.get("reserved"):
        log(f"tdm: {d} no longer declares a reservation")


def refresh(domains, t=None, get=fetch, log=print, state=None, save=True):
    """Check each domain not checked in the last RECHECK_DAYS days. Returns the state."""
    t = t or desk.now()
    state = load() if state is None else state
    for d in sorted({x for x in domains if x}):
        rec = state.get(d, {})
        last = desk._stamp(rec.get("checked", ""))
        wait = RECHECK_DAYS if rec.get("readable", True) else RECHECK_UNREADABLE_DAYS
        if last and t - last < timedelta(days=wait):
            continue
        how, readable = check(d, get)
        record(state, d, how, t, log, readable)
    if save:
        desk._save(path(), state)
    return state


def note_page(state, url, html_text, headers, t, log=print):
    """A page fetched for another reason that declares a reservation reserves its domain at once."""
    how = from_page(html_text, headers)
    d = domain(url)
    if how and d and not state.get(d, {}).get("reserved"):
        record(state, d, how, t, log)
    return bool(how)


def source_domains(sources):
    """The domains of the feeds and of the items they link to that the desk has on record: feed hosts from sources.json
    and the domains of the last days' article links (the feed host is often not the newsroom's own)."""
    out = {domain(s.get("url", "")) for s in sources.values()} if isinstance(sources, dict) else set()
    for post, _ in desk.posts():
        for u in (post.get("source_urls") or []) + (post.get("urls") or []):
            out.add(domain(u))
    return {d for d in out if d}


def drop(items, domains=None, log=print):
    """The feed items whose link is not on a reserved domain. Logs how many were left out, per domain."""
    domains = reserved_domains() if domains is None else domains
    if not domains:
        return list(items)
    keep, gone = [], {}
    for it in items:
        if is_reserved(it.get("url", ""), domains):
            gone[domain(it["url"])] = gone.get(domain(it["url"]), 0) + 1
        else:
            keep.append(it)
    if gone:
        log("tdm: left out " + ", ".join(f"{n} from {d}" for d, n in sorted(gone.items()))
            + " (TDM reservation, or a status that could not be read)")
    return keep
