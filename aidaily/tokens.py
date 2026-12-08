"""Token self-refresh (token-refresh.yml, weekly): the Threads token is renewed and stored back as the secret; the
Instagram token's end, if it has one, is recorded. Nothing here ever prints a token: every message is scrubbed of the
old and the new value (redact.py) before it is printed.

Threads, docs read 2026-12-01: developers.facebook.com/docs/threads/get-started/long-lived-tokens
  "Long-lived tokens are valid for 60 days"; GET graph.threads.net/refresh_access_token with grant_type=th_refresh_token
  and access_token; the token must be at least 24 hours old and not expired; the answer carries access_token,
  token_type and expires_in (seconds). A token not refreshed in 60 days expires and cannot be refreshed.

Instagram, docs read 2026-12-01: IG_TOKEN came from the app dashboard's "API setup with Unified login -> Generate token"
  and is used on graph.facebook.com. developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/migration-guide
  says Unified Login uses a Business Integration System User Access Token, and "Whether it expires depends on the
  configuration, and the configuration preview shows it"; refreshing is done through the "Business Integration System User
  Access Token Management API", which the page does not specify further. The refresh endpoint with grant_type=ig_refresh_token
  (developers.facebook.com/documentation/instagram-platform/reference/refresh_access_token) is for Instagram User tokens on
  graph.instagram.com, not this one. So the docs give no refresh this desk can call with the token alone, and no fixed
  lifetime: the token's own debug_token answer (expires_at 0 = never) decides, and a real date goes to desk.json
  token_expiry.instagram, where liveness.token_dates() warns 10 days ahead.

Daily run (token-refresh.yml, from the tick and its own cron), 8 Dec 2026, "Ops" in AUTONOMY-PLAN.md: each token has its own
step; a token is renewed when it is REFRESH_EVERY old, not on a fixed weekday, so a failed day is retried the next day. Every
try is written to state/tokens.json (when, how many in a row failed) and, when it worked or did not, to state/selfrun.json.
  Instagram: when debug_token gives a real end, GET graph.instagram.com/refresh_access_token (grant_type=ig_refresh_token),
    docs read 2026-12-08: "long-lived Instagram User token at least 24 hours old, not expired, valid 60 days after the refresh".
    The Unified-login token on graph.facebook.com is a system-user token that endpoint refuses: that answer is recorded as "manual"
    (once, not as a failure) and the health line at 14 days before the end is the safety net.
  Facebook: a long-lived USER token in FB_PAGE_TOKEN is turned into the Page token (GET /me/accounts), which does not expire
    (developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived, read 2026-12-08), and that is stored instead.
  YouTube: the OAuth refresh token is not rotated by Google, so nothing is stored; the daily exchange proves it still works. A
    consent screen left in "Testing" makes refresh tokens die after 7 days (developers.google.com/identity/protocols/oauth2,
    "Refresh token expiration"), and one unused for 6 months dies too: invalid_grant is named as that.
  SECRETS_PAT: GitHub answers every request made with a fine-grained token with github-authentication-token-expiration.

The new secret is written with `gh secret set` (GitHub CLI, on every hosted runner): it reads the repository's public
key and sends PUT /repos/{owner}/{repo}/actions/secrets/{name} with the value in a libsodium sealed box, the method
GitHub documents (docs.github.com/en/rest/actions/secrets#create-or-update-a-repository-secret). The value goes in on
stdin, never on the command line. The credential is SECRETS_PAT (fine-grained, this repository, Secrets read/write);
without it the run says so in one line and changes nothing.
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from . import desk, redact
from .feeds import CTX

THREADS_REFRESH = "https://graph.threads.net/refresh_access_token"
LIFETIME = timedelta(days=60)
MIN_AGE = timedelta(hours=24)
EXPIRY_WARN = 14   # days before an end the desk cannot move that the health issue says so (liveness.EXPIRY_WARN_DAYS)
REFRESH_EVERY = timedelta(days=7)   # a token is renewed when this old; the run is daily, so a failed day is retried the next day
IG_REFRESH = "https://graph.instagram.com/refresh_access_token"
GRAPH = "https://graph.facebook.com/v27.0"


class TokenError(RuntimeError):
    pass


def scrub(text, *values):
    return redact.scrub(str(text), extra=[v for v in values if v])


def threads_due(expiry_day, t):
    """(refresh now?, why). The token's age is read from its recorded end (desk.json token_expiry.threads): 60 days
    before that it was made or last refreshed. Refreshed once it is 24 hours old and while it has not expired."""
    if not expiry_day:
        return True, "no expiry recorded in desk.json; trying the refresh"
    try:
        end = datetime.fromisoformat(expiry_day).replace(tzinfo=timezone.utc)
    except ValueError:
        return True, f"expiry {expiry_day!r} in desk.json is not a date; trying the refresh"
    if end <= t:
        return False, f"expired on {expiry_day}: it cannot be refreshed, a new token has to be made by hand (docs/runbook.md)"
    age = t - (end - LIFETIME)
    if age < MIN_AGE:
        return False, f"refreshed or made {age.total_seconds() / 3600:.0f} hours ago; Meta refreshes a token at least 24 hours old"
    return True, f"{age.days} days old, expires {expiry_day}"


def refresh_threads(token, opener=urllib.request.urlopen):
    """(new token, seconds until it expires). Errors carry no token."""
    url = THREADS_REFRESH + "?" + urllib.parse.urlencode({"grant_type": "th_refresh_token", "access_token": token})
    from . import metaguard
    try:
        metaguard.guard(url)
    except metaguard.MetaBlocked as e:
        raise TokenError(f"threads refresh: {e}") from None
    try:
        with opener(urllib.request.Request(url), timeout=30, context=CTX) as r:
            got = json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read()[:300]
        metaguard.note(body.decode("utf-8", "replace"))
        raise TokenError(scrub(f"threads refresh: HTTP {e.code}: {body!r}", token)) from None
    except urllib.error.URLError as e:
        raise TokenError(scrub(f"threads refresh: {e.reason}", token)) from None
    new, secs = got.get("access_token"), got.get("expires_in")
    if not new or not isinstance(secs, int):
        raise TokenError(scrub(f"threads refresh: no token in the answer (fields: {sorted(got)})", token, new))
    redact.register(new)
    return new, secs


def write_secret(name, value, pat, repo, runner=subprocess.run):
    """Store `value` as the repository secret `name` through the GitHub CLI; the value on stdin only."""
    env = {**os.environ, "GH_TOKEN": pat}
    r = runner(["gh", "secret", "set", name, "--repo", repo], input=value, text=True, capture_output=True, env=env, timeout=60)
    if r.returncode != 0:
        raise TokenError(scrub(f"gh secret set {name}: exit {r.returncode}: {(r.stderr or r.stdout or '')[:300]}", value, pat))


def set_expiry(name, day, path=None):
    """Write token_expiry.<name> in desk.json, changing only that block (day None removes the entry)."""
    path = path or desk.HERE / "desk.json"
    text = path.read_text()
    # the block as written by hand too: on one line, or with its entries in any order (no nested braces in it)
    m = re.search(r'(?m)^  "token_expiry": (\{[^{}]*\})', text)
    cur = json.loads(m.group(1)) if m else {}
    if day:
        cur[name] = day
    else:
        cur.pop(name, None)
    block = json.dumps(cur, indent=2).replace("\n", "\n  ")
    if m:
        text = text[:m.start(1)] + block + text[m.end(1):]
    else:
        text = text.replace('\n  "weekly_reminders"', f'\n  "token_expiry": {block},\n  "weekly_reminders"', 1)
    # a date that did not land is a warning that never comes: say so, and leave the file as it was
    if json.loads(text).get("token_expiry") != cur:
        raise TokenError(f"token_expiry.{name} could not be written to {path.name}: its block was not found")
    path.write_text(text)
    desk.CONFIG["token_expiry"] = cur


def threads_wanted(expiry_day, t):
    """(renew now?, why): refreshable (threads_due) and at least REFRESH_EVERY old, or no date to judge by."""
    due, why = threads_due(expiry_day, t)
    if not due or not expiry_day or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(expiry_day)):
        return due, why
    age = t - (datetime.fromisoformat(expiry_day).replace(tzinfo=timezone.utc) - LIFETIME)
    if age < REFRESH_EVERY:
        return False, f"{age.days} days old, renewed at {REFRESH_EVERY.days}; nothing to do (ends {expiry_day})"
    return True, why


def _blocked(e):
    """metaguard.guard's text: the call was never sent because the app is blocked."""
    return "Meta calls are paused until" in str(e)


def _failed(name, e, t, hard=True):
    """Bookkeeping for a renewal that did not work; the Meta block is the block alarm's to report, not a token failure."""
    from . import selfrun
    if _blocked(e):
        print(f"::warning::token-refresh: {name} not tried: {e}")
        return 0
    msg = scrub(e)
    print(f"::error::token-refresh: {name} not renewed: {msg}", file=sys.stderr)
    rec = selfrun.token_note(name, False, msg, t=t)
    selfrun.event("failed", f"token:{name}", f"not renewed ({rec['fails']} in a row): {msg[:160]}", t)
    return 1 if hard else 0


def _renewed(name, day, t, how="refresh"):
    from . import selfrun
    selfrun.token_note(name, True, ends=day, how=how, t=t)
    selfrun.event("healed", f"token:{name}", f"renewed, ends {day}", t)


def threads(t=None, opener=urllib.request.urlopen, runner=subprocess.run, path=None):
    """The daily Threads step. Returns 0 (done or nothing to do, a missing SECRETS_PAT included) or 1."""
    t = t or desk.now()
    pat, token, repo = os.environ.get("SECRETS_PAT", ""), os.environ.get("THREADS_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not pat:
        print("token-refresh: SECRETS_PAT is not set, so a refreshed token could not be stored; nothing refreshed")
        return 0
    if not token or not repo:
        print("token-refresh: THREADS_TOKEN or GITHUB_REPOSITORY is not set; nothing refreshed")
        return 0
    due, why = threads_wanted((desk.CONFIG.get("token_expiry") or {}).get("threads"), t)
    print(f"token-refresh: threads {why}")
    if not due:
        return 0
    try:
        new, secs = refresh_threads(token, opener)
        write_secret("THREADS_TOKEN", new, pat, repo, runner)
    except Exception as e:  # noqa: BLE001  one scrubbed line and a red run; the old token still works until its date
        return _failed("threads", scrub(e, token, pat), t)
    day = f"{(t + timedelta(seconds=secs)).date():%Y-%m-%d}"
    try:
        set_expiry("threads", day, path)
    except TokenError as e:  # the new token is stored; only its date is missing, and the run says so in red
        print(f"::error::token-refresh: threads token stored, but {e}; put \"threads\": \"{day}\" there by hand", file=sys.stderr)
        return 1
    print(f"token-refresh: threads token refreshed and stored; expires {day}")
    _renewed("threads", day, t)
    return 0


def recorded(name, path=None):
    """token_expiry.<name> as written in desk.json (the file, not the loaded config), or None."""
    path = path or desk.HERE / "desk.json"
    return (json.loads(path.read_text()).get("token_expiry") or {}).get(name)


def _no_record_is_unknown(path):
    """A token with no entry in token_expiry never warns. When the read fails (the 7 Dec Meta block) and nothing is
    recorded, write "unknown", which the daily health check names, instead of leaving the gap silent."""
    try:
        if not recorded("instagram", path):
            set_expiry("instagram", "unknown", path)
    except (TokenError, OSError, ValueError):
        pass


def instagram(client=None, path=None, t=None, opener=urllib.request.urlopen, runner=subprocess.run):
    """Record the Instagram token's end as Meta reports it (debug_token). Returns 0, or 1 when it cannot be read.
    A token Meta says never expires is recorded as "never" (an entry that is absent cannot be told from one never read)."""
    app_id, app_secret = os.environ.get("IG_APP_ID", "").strip(), os.environ.get("IG_APP_SECRET", "").strip()
    secrets_ = (os.environ.get("IG_TOKEN", ""), app_secret)
    try:
        if client is None:
            from .instagram import Client
            client = Client()
        try:
            got = client.token_expiry()
        except Exception as e:  # noqa: BLE001
            # the Unified-login token cannot inspect itself (ping, 1 Dec 2026): an app token can
            if not re.search(r"app access token", str(e), re.I):
                raise
            if not (app_id and app_secret):
                set_expiry("instagram", "unknown", path)
                print("::warning::token-refresh: instagram expiry unknown: Meta's debug_token needs an app token for this "
                      "token. Store IG_APP_ID and IG_APP_SECRET (the app's id and secret) as secrets and the date is read here")
                return 1
            redact.register(app_secret)
            got = client.token_expiry(app_token=f"{app_id}|{app_secret}")
    except Exception as e:  # noqa: BLE001
        print(f"::warning::token-refresh: instagram expiry not read: {scrub(e, *secrets_)[:200]}")
        if _blocked(e):   # the Meta block pause (metaguard): its own health line says so, and the recorded date stays as it was
            return 0
        _no_record_is_unknown(path)
        return 1
    exp, data = got.get("expires"), got.get("data_access")
    note = f"; data access until {data:%Y-%m-%d}" if data else ""
    t = t or desk.now()
    try:
        set_expiry("instagram", "never" if exp is None else f"{exp:%Y-%m-%d}", path)
    except TokenError as e:
        print(f"::warning::token-refresh: instagram expiry read ({f'{exp:%Y-%m-%d}' if exp else 'none'}) but not recorded: {e}")
        return 1
    if exp is not None:
        return refresh_instagram(exp, os.environ.get("IG_TOKEN", ""), t, opener, runner, path)
    print(f"token-refresh: instagram token has no expiry (debug_token expires_at 0, a system-user token); recorded as never{note}")
    return 0


def _http(method, url, headers=None, body=None, timeout=30):
    """(status, headers, bytes) for one call; HTTP errors are answers, not exceptions. Meta hosts honour the block pause."""
    from . import metaguard
    metaguard.guard(url)
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        raw = e.read()
        metaguard.note(raw.decode("utf-8", "replace"))
        return e.code, dict(e.headers or {}), raw
    except urllib.error.URLError as e:
        raise TokenError(f"{urllib.parse.urlparse(url).hostname}: {e.reason}") from None


def _json(raw):
    try:
        got = json.loads(raw or b"{}")
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}


def _err(got, status):
    e = got.get("error")
    if isinstance(e, dict):
        return f"HTTP {status}: {e.get('message', '?')} (code {e.get('code', '?')})"
    return f"HTTP {status}: {e or 'no error text'}"


def refresh_instagram(exp, token, t, opener=urllib.request.urlopen, runner=subprocess.run, path=None):
    """Renew an Instagram-Login (graph.instagram.com) long-lived token that has a real end. The refresh endpoint refuses the
    Unified-login system-user token: that answer is recorded once as "manual" and is not a failure, because the health line
    14 days before the end is that token's alarm."""
    from . import selfrun
    left = (exp.date() - t.date()).days
    age = t - (exp - LIFETIME)
    if age < REFRESH_EVERY and left > 30:
        print(f"token-refresh: instagram {age.days} days old, ends {exp:%Y-%m-%d}; nothing to do")
        return 0
    pat, repo = os.environ.get("SECRETS_PAT", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not (pat and repo and token):
        print("token-refresh: instagram is due but SECRETS_PAT, GITHUB_REPOSITORY or IG_TOKEN is not set; nothing refreshed")
        return 0
    prev = (selfrun.token_state().get("instagram") or {}).get("how")
    url = IG_REFRESH + "?" + urllib.parse.urlencode({"grant_type": "ig_refresh_token", "access_token": token})
    try:
        status, _, raw = _http("GET", url)
        got = _json(raw)
        if status >= 500:
            raise TokenError(scrub(f"instagram refresh: {_err(got, status)}", token))
        if status >= 400:   # the token is valid (debug_token just read it) and this endpoint refuses it: the wrong token type
            if prev != "manual":
                selfrun.event("failed", "token:instagram", f"this token type cannot be renewed by the desk ({scrub(_err(got, status), token)[:120]}); "
                              f"it ends {exp:%Y-%m-%d} and the health line warns {EXPIRY_WARN} days before")
            selfrun.token_note("instagram", True, ends=f"{exp:%Y-%m-%d}", how="manual", t=t)
            print(f"token-refresh: instagram refresh refused ({status}); recorded as renewed by hand, ends {exp:%Y-%m-%d}")
            return 0
        new, secs = got.get("access_token"), got.get("expires_in")
        if not new or not isinstance(secs, int):
            raise TokenError(scrub(f"instagram refresh: no token in the answer (fields: {sorted(got)})", token, new))
        redact.register(new)
        write_secret("IG_TOKEN", new, pat, repo, runner)
    except Exception as e:  # noqa: BLE001
        return _failed("instagram", scrub(e, token, pat), t, hard=left <= EXPIRY_WARN)
    day = f"{(t + timedelta(seconds=secs)).date():%Y-%m-%d}"
    try:
        set_expiry("instagram", day, path)
    except TokenError as e:
        print(f"::error::token-refresh: instagram token stored, but {e}; put \"instagram\": \"{day}\" there by hand", file=sys.stderr)
        return 1
    print(f"token-refresh: instagram token refreshed and stored; expires {day}")
    _renewed("instagram", day, t)
    return 0


def _app_creds():
    for a, b in (("FB_APP_ID", "FB_APP_SECRET"), ("IG_APP_ID", "IG_APP_SECRET")):
        i, sec = os.environ.get(a, "").strip(), os.environ.get(b, "").strip()
        if i and sec:
            redact.register(sec)
            return i, sec
    return None


def _debug(tok, http=_http, app=None):
    """debug_token's data for `tok`: the token inspects itself, or the app's token does when Meta asks for one."""
    for who in (tok, f"{app[0]}|{app[1]}" if app else None):
        if not who:
            continue
        status, _, raw = http("GET", f"{GRAPH}/debug_token?" + urllib.parse.urlencode({"input_token": tok, "access_token": who}))
        got = _json(raw)
        if status < 400 and got.get("data"):
            return got["data"]
        last = _err(got, status)
    raise TokenError(scrub(f"facebook debug_token: {last}", tok, *(app or ())))


def _day(ts):
    return f"{datetime.fromtimestamp(ts, timezone.utc):%Y-%m-%d}" if ts else None


def facebook(t=None, http=_http, runner=subprocess.run, path=None):
    """Keep FB_PAGE_TOKEN a token that does not expire. A Page token (type PAGE) already is: its date is the data-access window
    Meta reports, and only a person re-authorising the app moves it. A long-lived USER token is exchanged for the Page token it
    manages (GET /me/accounts), which does not expire, and that is stored in its place; platforms.Facebook takes either."""
    t = t or desk.now()
    new = ""
    tok, page_id = os.environ.get("FB_PAGE_TOKEN", ""), os.environ.get("FB_PAGE_ID", "").strip()
    pat, repo = os.environ.get("SECRETS_PAT", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not tok:
        print("token-refresh: FB_PAGE_TOKEN is not set; nothing checked")
        return 0
    app = _app_creds()
    try:
        info = _debug(tok, http, app)
        kind, ends_at, data_at = info.get("type"), info.get("expires_at"), info.get("data_access_expires_at")
        if info.get("is_valid") is False:
            raise TokenError("facebook: Meta says the token is no longer valid; a person has to make a new one (docs/runbook.md)")
        how = "never expires" if kind == "PAGE" and not ends_at else "user token"
        if kind == "USER" and pat and repo:
            how, new = _derive_page_token(tok, page_id, app, http, runner, pat, repo)
            info = _debug(new, http, app)
            ends_at, data_at = info.get("expires_at"), info.get("data_access_expires_at")
        day = _day(data_at) if ends_at in (0, None) else _day(ends_at)
        set_expiry("facebook", day or "never", path)
    except Exception as e:  # noqa: BLE001
        return _failed("facebook", scrub(e, tok, pat, new), t, hard=True)
    print(f"token-refresh: facebook token {how}; recorded end {day or 'never'}"
          + (f" (token itself: {_day(ends_at) or 'no end'}, data access: {_day(data_at) or 'no end'})"))
    from . import selfrun
    selfrun.token_note("facebook", True, ends=day or "never", how=how, t=t)
    if how.startswith("swapped"):
        selfrun.event("healed", "token:facebook", f"stored the Page token in place of the user token; {how}", t)
    return 0


def _derive_page_token(user_tok, page_id, app, http, runner, pat, repo):
    """The Page token for the Page the user token manages, stored as FB_PAGE_TOKEN when it does not expire. Returns (the way, the token)."""
    for attempt in (0, 1):
        status, _, raw = http("GET", f"{GRAPH}/me/accounts?" + urllib.parse.urlencode(
            {"fields": "id,name,access_token", "access_token": user_tok}))
        got = _json(raw)
        if status >= 400:
            raise TokenError(scrub(f"facebook /me/accounts: {_err(got, status)}", user_tok))
        pages = got.get("data") or []
        pick = [p for p in pages if p.get("id") == page_id] or [p for p in pages if "boardread" in (p.get("name") or "").lower()]
        if len(pick) != 1 or not pick[0].get("access_token"):
            raise TokenError(f"facebook: the user token manages {len(pages)} Page(s) and none is clearly BoardRead")
        new = pick[0]["access_token"]
        redact.register(new)
        if not _debug(new, http, app).get("expires_at"):   # 0: this Page token does not expire
            write_secret("FB_PAGE_TOKEN", new, pat, repo, runner)
            return "swapped the user token for the Page token, which does not expire", new
        if attempt or not app:   # a Page token from a short-lived user token expires: exchange the user token first
            raise TokenError("facebook: the Page token still expires; store a long-lived user token (a short-lived one was given)"
                             if not app else "facebook: the Page token still expires after the exchange")
        status, _, raw = http("GET", f"{GRAPH}/oauth/access_token?" + urllib.parse.urlencode(
            {"grant_type": "fb_exchange_token", "client_id": app[0], "client_secret": app[1], "fb_exchange_token": user_tok}))
        got = _json(raw)
        if status >= 400 or not got.get("access_token"):
            raise TokenError(scrub(f"facebook exchange: {_err(got, status)}", user_tok, *app))
        user_tok = got["access_token"]
        redact.register(user_tok)
    raise TokenError("facebook: no Page token that does not expire")   # unreachable; the loop returns or raises


def youtube(t=None, http=None):
    """Prove the YouTube refresh token still turns into an access token (shorts.access_token, the call the upload makes). Google
    does not rotate a refresh token, so there is nothing to store; an unused one lapses after 6 months and any one of an app whose
    OAuth consent screen is in Testing after 7 days, which is named here, because only a person can consent again."""
    from . import selfrun, shorts
    t = t or desk.now()
    env = os.environ
    if not all(env.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")):
        print("token-refresh: YouTube secrets are not set; nothing checked")
        return 0
    try:
        shorts.access_token(http or shorts._http)
    except Exception as e:  # noqa: BLE001  shorts.Rejected carries the error code only
        text = scrub(e, env.get("YT_REFRESH_TOKEN"), env.get("YT_CLIENT_SECRET"))
        dead = "invalid_grant" in text
        why = (text + ". The refresh token was revoked or has expired: 7 days after it was made when the Google Cloud OAuth consent "
               "screen is in Testing (set it to In production), 6 months after its last use otherwise. Run scripts/youtube_token.py "
               "and store the new YT_REFRESH_TOKEN.") if dead else text
        print(f"::error::token-refresh: youtube not renewed: {why}", file=sys.stderr)
        selfrun.token_note("youtube", False, why, dead=dead, t=t)
        selfrun.event("failed", "token:youtube", why[:200], t)
        return 1
    selfrun.token_note("youtube", True, how="checked daily (refresh token is not rotated)", t=t)
    print("token-refresh: youtube refresh token still works")
    return 0


def github_pat(t=None, http=_http):
    """The expiry GitHub states for SECRETS_PAT (the header of any answer to a fine-grained token), recorded as
    token_expiry.secrets_pat so the 14-day warning covers the key that does all the renewing; and a note when the token
    reaches more than this repository (the 1 Dec 2026 decision: this repository only, Secrets read/write)."""
    from . import selfrun
    t = t or desk.now()
    pat, repo = os.environ.get("SECRETS_PAT", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not pat or not repo:
        print("token-refresh: SECRETS_PAT or GITHUB_REPOSITORY is not set; nothing checked")
        return 0
    try:
        status, hdr, raw = http("GET", f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
                                {"Authorization": f"Bearer {pat}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        if status >= 400:
            raise TokenError(scrub(f"SECRETS_PAT cannot read this repository's secrets: HTTP {status}: {_json(raw).get('message', '?')}", pat))
        low = {k.lower(): v for k, v in hdr.items()}
        end = re.match(r"\d{4}-\d{2}-\d{2}", low.get("github-authentication-token-expiration", ""))
        scopes = low.get("x-oauth-scopes")
        wide = []
        if scopes:   # present only for a classic token, which cannot be limited to one repository
            wide.append(f"it is a classic token with scopes {scopes}")
        else:
            s2, _, r2 = http("GET", "https://api.github.com/user/repos?per_page=100", {"Authorization": f"Bearer {pat}"})
            names = [r.get("full_name") for r in (json.loads(r2 or b"[]") if s2 < 400 else []) if isinstance(r, dict)]
            if len(names) > 1:
                wide.append(f"it reaches {len(names)} repositories")
        if wide:
            selfrun.event("failed", "token:secrets_pat", "wider than the 1 Dec decision (this repository only): " + "; ".join(wide), t)
            print(f"::warning::token-refresh: SECRETS_PAT is wider than decided: {'; '.join(wide)}")
        day = end.group(0) if end else None
        if day:
            set_expiry("secrets_pat", day)
        else:
            print("::warning::token-refresh: GitHub sent no expiry for SECRETS_PAT (no expiry set, or a classic token)")
    except Exception as e:  # noqa: BLE001
        return _failed("secrets_pat", scrub(e, pat), t)
    selfrun.token_note("secrets_pat", True, ends=day or "", how="checked daily", t=t)
    print(f"token-refresh: SECRETS_PAT is accepted; GitHub says it ends {day or 'on no date'}")
    return 0
