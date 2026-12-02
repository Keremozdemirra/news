"""Removes secrets from text before it reaches a public place: a committed queue/state file or an Action log.

The repository and its logs are public. GitHub masks the exact secret values it knows, but not a value derived
from one (the Facebook Page token read through the user token) and not anything written into a committed file.
So every JSON file the desk saves and every line its Python code writes to stdout or stderr passes through
scrub(): the value of every secret environment variable and every registered derived secret, then the shapes
tokens have even when their variable is unknown. Output of subprocesses (git, curl, the claude CLI) writes to
the file descriptors directly and is not covered; GitHub's own masking is what covers those.

A value shorter than MIN_LEN is not replaced: THREADS_USER_ID is "me", and replacing every "me" turned an error
message into "<secret>ssage". Short values are identifiers, not credentials.
"""
import os
import re
import urllib.parse
from pathlib import Path

# The floor: names scrubbed even when no workflow file can be read. The full list is derived (secret_names()): a hand list
# missed ELEVENLABS_API_KEY, BUTTONDOWN_API_KEY and the YT_* credentials until 2026-12-02, though every workflow declared them.
SECRET_ENV = ("IG_TOKEN", "THREADS_TOKEN", "FB_PAGE_TOKEN", "BSKY_APP_PASSWORD", "TG_BOT_TOKEN",
              "CLAUDE_CODE_OAUTH_TOKEN", "GITHUB_TOKEN", "GH_TOKEN", "EIA_API_KEY", "SECRETS_PAT")
MIN_LEN = 12
WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"

# a name that holds a credential, wherever it was declared
CREDENTIAL_NAME = re.compile(r"(^|_)(TOKEN|SECRET|PASSWORD|PASSWD|PAT|PASSPHRASE|CREDENTIALS?|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY)(_|$)|_KEY$")
# declared as secrets but public identifiers or handles: replacing them would damage committed records (a Page id sits in
# every Facebook post URL); the ones shorter than MIN_LEN are ignored anyway
IDENTIFIER_NAME = re.compile(r"(_ID|_HANDLE|_CHANNEL)$")
# an environment variable named like a credential that holds something else (ACTIONS_ID_TOKEN_REQUEST_URL)
NOT_CREDENTIAL = re.compile(r"(_URL|_URI|_PATH|_FILE|_DIR|_NAME|_ID|_HANDLE|_CHANNEL)$")
_SECRET_REF = re.compile(r"\bsecrets\.([A-Za-z_][A-Za-z0-9_]*)")
_ENV_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*):\s*.*\$\{\{[^}]*\bsecrets\.")

PATTERNS = (
    # Meta tokens: EAA... (Facebook/Instagram), IGAA/IGQV... (Instagram login), THAA/THQV... (Threads)
    (re.compile(r"\b(EAA|IGAA|IGQV|THAA|THQV)[A-Za-z0-9_\-]{20,}"), "<token>"),
    # Telegram bot token: <digits>:<35 chars>
    (re.compile(r"\b\d{6,12}:[A-Za-z0-9_\-]{30,}"), "<token>"),
    # GitHub tokens
    (re.compile(r"\b(ghp|gho|ghs|ghu|ghr|github_pat)_[A-Za-z0-9_]{20,}"), "<token>"),
    # Anthropic / Claude Code OAuth tokens
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), "<token>"),
    # a token in a query string or a header, whatever its shape
    (re.compile(r"((?:access_token|api_key|apikey|token|password)=)[^&\s\"'<>]+", re.I), r"\1<token>"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{12,}", re.I), r"\1<token>"),
)


# secrets that exist only in memory, never in the environment: the Facebook Page token read through the user token
_DERIVED = set()


def register(value):
    """A secret made during the run (not an environment variable) that must be scrubbed like one."""
    if value and len(value) >= MIN_LEN:
        _DERIVED.add(value)


def declared(workflows=None):
    """{names} every workflow declares as a secret: the secret behind each `secrets.NAME` reference and the environment
    variable each one is handed to (the two can differ). Read from the files, so a secret added to a workflow is scrubbed
    from that commit on. Comment lines are skipped."""
    names = set()
    for f in sorted(Path(workflows or WORKFLOWS).glob("*.yml")):
        try:
            text = f.read_text()
        except OSError:
            continue
        for line in text.splitlines():
            line = re.sub(r"(^|\s)#.*$", "", line)
            names.update(_SECRET_REF.findall(line))
            m = _ENV_LINE.match(line)
            if m:
                names.add(m.group(1))
    return names


_DECLARED = None


def secret_names(environ=None, workflows=None):
    """The environment variable names whose values are scrubbed: the floor, every declared secret that holds a credential
    (not an identifier), and any variable in the environment named like a credential."""
    global _DECLARED
    if workflows is not None:
        found = declared(workflows)
    else:
        if _DECLARED is None:
            _DECLARED = declared()
        found = _DECLARED
    environ = os.environ if environ is None else environ
    names = set(SECRET_ENV) | {n for n in found if not IDENTIFIER_NAME.search(n)}
    return names | {n for n in environ if CREDENTIAL_NAME.search(n) and not NOT_CREDENTIAL.search(n)}


def values(environ=None, workflows=None):
    environ = os.environ if environ is None else environ
    got = {environ.get(k, "").strip() for k in secret_names(environ, workflows)} | _DERIVED
    return sorted((v for v in got if len(v) >= MIN_LEN), key=len, reverse=True)


def scrub(text, environ=None, extra=(), patterns=True):
    """patterns=False replaces only the known secret values: for whole files, where a token-shaped pattern
    could also match a story's URL. Error strings and log lines get both."""
    if not text:
        return text
    text = str(text)
    for v in [*values(environ), *(x for x in extra if x and len(x) >= MIN_LEN)]:
        text = text.replace(v, "<secret>").replace(urllib.parse.quote(v, safe=""), "<secret>")
    if patterns:
        for rx, sub in PATTERNS:
            text = rx.sub(sub, text)
    return text


ERROR_KEY = re.compile(r"error", re.I)


def scrub_data(data, environ=None):
    """A JSON-able structure with every string under an *error* key fully scrubbed; other strings keep their
    shape (the caller still runs a values-only pass over the serialised file)."""
    if isinstance(data, dict):
        return {k: (scrub(v, environ) if isinstance(v, str) and ERROR_KEY.search(str(k)) else scrub_data(v, environ))
                for k, v in data.items()}
    if isinstance(data, list):
        return [scrub_data(v, environ) for v in data]
    return data


class Stream:
    """A text stream that scrubs every write made through it: wraps sys.stdout and sys.stderr, so it covers what
    Python prints (print, tracebacks), not what a subprocess writes to the same descriptor."""

    def __init__(self, inner):
        self.inner = inner

    def write(self, s):
        return self.inner.write(scrub(s))

    def __getattr__(self, name):
        return getattr(self.inner, name)
