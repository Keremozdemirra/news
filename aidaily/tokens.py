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


def threads(t=None, opener=urllib.request.urlopen, runner=subprocess.run, path=None):
    """The weekly Threads step. Returns 0 (done or nothing to do, a missing SECRETS_PAT included) or 1."""
    t = t or desk.now()
    pat, token, repo = os.environ.get("SECRETS_PAT", ""), os.environ.get("THREADS_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not pat:
        print("token-refresh: SECRETS_PAT is not set, so a refreshed token could not be stored; nothing refreshed")
        return 0
    if not token or not repo:
        print("token-refresh: THREADS_TOKEN or GITHUB_REPOSITORY is not set; nothing refreshed")
        return 0
    due, why = threads_due((desk.CONFIG.get("token_expiry") or {}).get("threads"), t)
    print(f"token-refresh: threads {why}")
    if not due:
        return 0
    try:
        new, secs = refresh_threads(token, opener)
        write_secret("THREADS_TOKEN", new, pat, repo, runner)
    except Exception as e:  # noqa: BLE001  one scrubbed line and a red run; the old token still works until its date
        print(f"::error::token-refresh: threads not refreshed: {scrub(e, token, pat)}", file=sys.stderr)
        return 1
    day = f"{(t + timedelta(seconds=secs)).date():%Y-%m-%d}"
    try:
        set_expiry("threads", day, path)
    except TokenError as e:  # the new token is stored; only its date is missing, and the run says so in red
        print(f"::error::token-refresh: threads token stored, but {e}; put \"threads\": \"{day}\" there by hand", file=sys.stderr)
        return 1
    print(f"token-refresh: threads token refreshed and stored; expires {day}")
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


def instagram(client=None, path=None):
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
        _no_record_is_unknown(path)
        return 1
    exp, data = got.get("expires"), got.get("data_access")
    note = f"; data access until {data:%Y-%m-%d}" if data else ""
    try:
        set_expiry("instagram", "never" if exp is None else f"{exp:%Y-%m-%d}", path)
    except TokenError as e:
        print(f"::warning::token-refresh: instagram expiry read ({f'{exp:%Y-%m-%d}' if exp else 'none'}) but not recorded: {e}")
        return 1
    if exp is None:
        print(f"token-refresh: instagram token has no expiry (debug_token expires_at 0, a system-user token); recorded as never{note}")
    else:
        print(f"token-refresh: instagram token expires {exp:%Y-%m-%d}; the docs give no refresh for it, so the date is "
              f"recorded in desk.json and the health check warns 10 days ahead{note}")
    return 0
