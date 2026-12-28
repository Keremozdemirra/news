"""Public edit history (desk.json growth "edit_history"): every change to a published article's headline, summary, report or
"By the numbers" lines is a dated version, and /s/<id>/history/ shows each one as a word-level diff with the reason.

The ground truth is the git history of queue/<id>/post.json. The site is built from a shallow checkout, so the versions are
derived from git by `python3 -m aidaily history` (needs a full clone) into state/history.json, which the build reads. The
ledger is a cache of git, never a second record: a refresh recomputes it whole and every version carries the commit it came
from, linked to the public repository, so a reader can check it.

A version starts when the text of a public post differs from the version before it. The reason is the first of: a
corrections.json entry made in the same window (its "right" text), a rewrite the desk recorded on the post ("rewritten"), or
else the commit's own subject. Nothing here is estimated: a change with no recorded reason says so.
"""
import difflib
import html
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone

from . import desk

LEDGER = "history.json"
REPO_URL = "https://github.com/Keremozdemirra/news"
FIELDS = (("headline", "Headline"), ("dek", "Summary"), ("body", "Report"), ("numbers", "By the numbers"))
SLACK = timedelta(minutes=3)  # a correction's time and the commit that applied it differ by the length of one run
_cache = {}


def enabled():
    return desk.growth("edit_history")


def _squash(s):
    return re.sub(r"[ \t]+", " ", (s or "").strip())


def fields(post):
    """The four texts a reader sees on the article page, as plain strings."""
    ctx = post.get("context") or []
    return {"headline": _squash((post.get("headlines") or [""])[0]), "dek": _squash(post.get("dek")),
            "body": "\n".join(_squash(x) for x in (post.get("body") or "").split("\n") if x.strip()),
            "numbers": "\n".join(_squash(r.get("text")) for r in ctx if isinstance(r, dict) and r.get("text"))}


def _key(f):
    return tuple(f[k] for k, _ in FIELDS)


def is_public(post):
    return bool(post.get("published") or post.get("lead_published")) and (
        post.get("status") in ("published", "web") or (post.get("status") == "queued" and post.get("lead_published")))


def _utc(s):
    d = datetime.fromisoformat(s)
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def explain(post, at, since, corrections):
    """(kind, reason) for a change made at `at` (datetime), after the version dated `since`. Consumes the correction it uses."""
    for c in corrections:
        if c.get("withdrawn") or c.get("_used"):
            continue
        try:
            t = _utc(c["time"])
        except (KeyError, ValueError):
            continue
        if since - SLACK < t <= at + SLACK:
            c["_used"] = True
            return "correction", (c.get("right") or "").strip() or "A correction was applied."
    for r in post.get("rewritten") or []:
        try:
            t = _utc(r["at"])
        except (KeyError, ValueError, TypeError):
            continue
        if since - SLACK < t <= at + SLACK and r.get("why"):
            return "rewrite", f"The desk rewrote the text: {r['why']}."
    return "revision", ""


def derive(snapshots, corrections=()):
    """Versions of one article from its history: snapshots is [(sha, commit time iso, subject, post dict)], oldest first.
    The first public snapshot is the article as published; each later snapshot whose text differs adds a version."""
    corrections = [dict(c) for c in corrections]
    out = []
    for sha, when_, subject, post in snapshots:
        if not isinstance(post, dict) or not is_public(post):
            continue
        f = fields(post)
        if not f["headline"]:
            continue
        if not out:
            first = post.get("published") or post.get("lead_published") or when_
            out.append({"at": _iso(_utc(first)), "sha": sha, "kind": "published", "reason": "Published.", **f})
            continue
        if _key(f) == _key(out[-1]):
            continue
        at = _utc(when_)
        kind, reason = explain(post, at, _utc(out[-1]["at"]), corrections)
        if kind == "correction":
            # the Corrections page dates a fix by corrections.json; this page uses the same time, not the later commit's
            hit = next(c for c in corrections if c.get("_used") and not c.get("_dated"))
            hit["_dated"] = True
            at = max(_utc(hit["time"]), _utc(out[-1]["at"]))
        if kind == "revision":
            note = subject.strip()
            note = note if len(note) <= 100 else note[:100].rsplit(" ", 1)[0] + "…"
            reason = f"Revised by the desk. No reason was recorded; the commit says: {note or 'nothing'}"
        out.append({"at": _iso(at), "sha": sha, "kind": kind, "reason": reason, **f})
    return out


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def git_snapshots(repo):
    """{post id: [(sha, commit time, subject, post dict)]} oldest first, from every commit that touched a post.json."""
    if git(repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise RuntimeError("shallow clone: the edit history needs the full git history (fetch-depth: 0)")
    log = git(repo, "log", "--reverse", "--no-renames", "--format=%x01%H%x02%cI%x02%s", "--raw", "--no-abbrev", "--", "queue/*/post.json")
    snaps, blobs = {}, []
    for chunk in log.split("\x01")[1:]:
        head, *rows = chunk.strip("\n").split("\n")
        sha, ts, subject = head.split("\x02", 2)
        for row in rows:
            m = re.match(r":\d+ \d+ [0-9a-f]+ ([0-9a-f]+) ([AM])\tqueue/([^/]+)/post\.json$", row)
            if m:
                blobs.append((m.group(3), sha, ts, subject, m.group(1)))
    for pid, sha, ts, subject, blob in blobs:
        try:
            post = json.loads(git(repo, "cat-file", "-p", blob))
        except (ValueError, subprocess.CalledProcessError):
            continue
        snaps.setdefault(pid, []).append((sha, ts, subject, post))
    return snaps


def corrections_by_id():
    try:
        rows = json.loads((desk.HERE / "corrections.json").read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for c in rows if isinstance(rows, list) else []:
        if isinstance(c, dict) and c.get("id"):
            out.setdefault(c["id"], []).append(c)
    return out


def refresh(repo=None):
    """Recompute state/history.json from git. Only articles that changed are kept (two versions or more). Returns the ledger."""
    repo = repo or desk.HERE
    fixes = corrections_by_id()
    ledger = {}
    for pid, snaps in sorted(git_snapshots(repo).items()):
        versions = derive(snaps, fixes.get(pid, []))
        if len(versions) > 1:
            ledger[pid] = versions
    desk._save(desk.STATE / LEDGER, ledger)
    _cache.clear()
    return ledger


def load():
    path = desk.STATE / LEDGER
    try:
        stamp = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
    except OSError:
        return {}
    if _cache.get("stamp") != stamp:
        try:
            data = json.loads(path.read_text())
        except ValueError:
            data = {}
        _cache.update(stamp=stamp, data=data if isinstance(data, dict) else {})
    return _cache["data"]


def versions(pid):
    return load().get(pid, []) if enabled() else []


def changes(pid):
    """Number of changes after the article was published."""
    return max(len(versions(pid)) - 1, 0)


def badge(p, base):
    """'Changed N times' under the byline, linking the diffs; empty when the article never changed or the switch is off."""
    v = versions(p["id"])
    if len(v) < 2:
        return ""
    n = len(v) - 1
    last = v[-1]["at"]
    return (f'<p class="edits"><a href="{base}/s/{html.escape(p["id"])}/history/">Changed {n} time{"s" * (n != 1)}</a>, '
            f'last {_when(last)}. See what changed.</p>')


def _when(s):
    return _utc(s).strftime("%-d %b %Y, %H:%M UTC")


TOKEN = re.compile(r"\n|[^\s]+")


def diff_html(old, new):
    """Word-level diff as HTML. Deletions and insertions carry a visible marker and a spoken label as well as a style,
    so colour is never the only signal."""
    a, b = TOKEN.findall(old or ""), TOKEN.findall(new or "")
    out = []

    def words(toks):
        return " ".join(html.escape(t) for t in toks if t != "\n")

    def piece(tag, label, toks):
        marks = ("{-", "-}") if tag == "del" else ("{+", "+}")
        return (f'<{tag}><span class="dmk" aria-hidden="true">{marks[0]}</span><span class="sr">{label}: </span>{words(toks)}'
                f'<span class="dmk" aria-hidden="true">{marks[1]}</span></{tag}>')

    def plain(toks):
        return "".join("<br>" if t == "\n" else html.escape(t) + " " for t in toks).strip()

    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(plain(a[i1:i2]))
        else:
            if i2 > i1 and any(t != "\n" for t in a[i1:i2]):
                out.append(piece("del", "Deleted", a[i1:i2]))
            if j2 > j1 and any(t != "\n" for t in b[j1:j2]):
                out.append(piece("ins", "Inserted", b[j1:j2]))
            elif j2 > j1:
                out.append(plain(b[j1:j2]))
    return " ".join(x for x in out if x).replace("<br> ", "<br>")


def commit_link(sha):
    return f'<a href="{REPO_URL}/commit/{html.escape(sha)}" rel="noopener" target="_blank">commit {html.escape(sha[:7])}</a>'


def history_page(p, base, v):
    """Body of /s/<id>/history/: newest change first, each with its date, reason and the diff of the fields that changed."""
    e = html.escape
    items = []
    for i in range(len(v) - 1, 0, -1):
        old, new, kind = v[i - 1], v[i], v[i]["kind"]
        label = {"correction": "Correction", "rewrite": "Rewrite", "revision": "Revision"}.get(kind, "Change")
        rows = "".join(f'<div class="dfield"><h3>{name}</h3><p class="dtext">{diff_html(old[k], new[k])}</p></div>'
                       for k, name in FIELDS if old[k] != new[k])
        link = f' See <a href="{base}/corrections/">Corrections</a>.' if kind == "correction" else ""
        items.append(f'<li class="dver"><h2><time datetime="{e(new["at"])}">{_when(new["at"])}</time> <span class="dkind">{label}</span></h2>'
                     f'<p class="dwhy"><b>Why:</b> {e(re.sub(r"^Correction: ", "", new["reason"]))}{link} <span class="dsrc">Source: {commit_link(new["sha"])} in the public repository.</span></p>'
                     f'{rows}</li>')
    first = v[0]
    legend = ('<p class="dlegend">How to read the changes: <del><span class="dmk" aria-hidden="true">{-</span><span class="sr">Deleted: </span>'
              'deleted words<span class="dmk" aria-hidden="true">-}</span></del> are struck through and wrapped in {- -}; '
              '<ins><span class="dmk" aria-hidden="true">{+</span><span class="sr">Inserted: </span>inserted words'
              '<span class="dmk" aria-hidden="true">+}</span></ins> are underlined and wrapped in {+ +}. Unmarked words did not change.</p>')
    return (f'<div class="pagehead"><h1>Changes to this article</h1><p><a href="{base}/s/{e(p["id"])}/">{e((p.get("headlines") or [""])[0])}</a></p></div>'
            f'<div class="prose hist"><p>Published {_when(first["at"])}. Changed {len(v) - 1} time{"s" * (len(v) != 2)} since, newest first. '
            f'Every change is a commit in the public repository.</p>{legend}<ol class="dlist">{"".join(items)}</ol></div>')


def pages(shown, base):
    """[(path, title, body, description, indexed, lastmod)] for every shown article that has changed."""
    if not enabled():
        return []
    from .site import tab_title
    out = []
    for p in shown:
        v = versions(p["id"])
        if len(v) > 1:
            out.append((f"/s/{p['id']}/history/", tab_title("Changes to " + (p.get("headlines") or ["this article"])[0]), history_page(p, base, v),
                        "Every change to this article, word by word, with the reason.", False, v[-1]["at"]))
    return out
