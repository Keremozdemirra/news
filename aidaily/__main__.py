"""python3 -m aidaily run [--sources PATH] [--out DIR] [--top N]

Fetches every working source, ranks the stories of the last 36 hours and
writes out/<date>/digest.json, digest.md and feeds.log.
"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import copy, feeds, fulltext, rank, tdm

HERE = Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = HERE / "sources.json"


def load_sources(path):
    data = json.loads(Path(path).read_text())
    rows = data["working"] if isinstance(data, dict) else data
    return {r["id"]: r for r in rows if r.get("type") in ("rss", "atom", "json")}


DISCUSSION = {"HN Front Page", "HN Algolia Search AI", "Product Hunt"}


def plan(stories):
    """Assign the day's stories to the recurring formats."""
    # a story only Hacker News carries is a discussion; it needs an outlet or a lab behind it
    ai = [s for s in stories if s["category"] not in ("business", "research")
          and set(s["outlets"]) - DISCUSSION]
    breaking = ai[:3]
    fund = [s for s in ai if s["category"] == "funding" and s not in breaking]
    biz = [s for s in stories if s["category"] in ("business", "markets") and set(s["outlets"]) - DISCUSSION]
    return {
        "breaking": breaking,
        "funding": fund[:3],
        "top": ai[:5],
        "business": biz[:2],
    }


def to_md(day, stories, slots, errors, n_items, n_sources):
    lines = [f"# AI daily digest, {day}", "",
             f"{n_items} items from {n_sources} sources, {len(stories)} stories after clustering. "
             f"{len(errors)} feeds failed (see feeds.log).", ""]
    for name, rows in slots.items():
        lines += [f"## {name}", ""]
        for s in rows:
            lines.append(f"- [{s['title']}]({s['url']}) · {s['category']} · score {s['score']} · "
                         f"{len(s['outlets'])} outlets: {', '.join(s['outlets'])}")
        lines.append("")
    lines += ["## top 30", ""]
    for s in stories[:30]:
        lines.append(f"- {s['score']:6.2f} · {s['category']:9} · [{s['title']}]({s['url']}) ({s['source']})")
    return "\n".join(lines) + "\n"


def run(args):
    sources = load_sources(args.sources)
    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(feeds.fetch, sources.values()))
    items, errors = [], []
    for src, (got, err) in zip(sources.values(), results):
        if err:
            errors.append(f"{src['id']}\t{err}")
        items += got
    from . import onrecord
    said = onrecord.items()  # what leaders said on the record, heard by onrecord.yml
    if said:
        sources = {**sources, **{s["id"]: s for s in (onrecord.SOURCE, onrecord.WH_SOURCE)}}
        items += said
        print(f"onrecord: {len(said)} statement(s) offered: " + "; ".join(i["title"][:80] for i in said))
    items = tdm.drop(items)  # a publisher's TDM reservation: none of its text is read (legal pass D2)
    # sport is ranked on its own: it never competes with business for a slot, and its cap is separate
    is_sport = lambda i: sources.get(i["source_id"], {}).get("category") == "sport"  # noqa: E731
    stories = rank.rank([i for i in items if not is_sport(i)], sources)
    sport = rank.rank([i for i in items if is_sport(i)], sources)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out = Path(args.out) / day
    out.mkdir(parents=True, exist_ok=True)
    slots = plan(stories)
    (out / "digest.json").write_text(json.dumps(
        {"generated": datetime.now(timezone.utc).isoformat(), "items": len(items),
         "sources": len(sources), "slots": slots, "stories": stories[: args.top], "sport": sport[:args.top]}, indent=1))
    (out / "digest.md").write_text(to_md(day, stories, slots, errors, len(items), len(sources)))
    (out / "feeds.log").write_text("\n".join(errors) + "\n")
    print(f"{len(items)} items, {len(sources)} sources, {len(errors)} failed, {len(stories)} news, {len(sport)} sport -> {out}")
    return out


def _chosen(slots):
    chosen, seen = [], set()
    for rows in slots.values():
        for s in rows:
            if s["url"] not in seen:
                seen.add(s["url"])
                chosen.append(s)
    return chosen


def prepare(args):
    """Fetch and rank, then write copy-request.md for the Claude session that writes the copy."""
    from . import desk
    try:
        desk.reaudit_held()
    except Exception as e:  # noqa: BLE001  a recovery step never stops the news run
        print(f"re-audit failed: {e}")
    out = run(args)
    digest = json.loads((out / "digest.json").read_text())
    chosen = _chosen(digest["slots"])
    fulltext.gather(chosen)  # growth.fulltext: the writer's facts from the public article pages (aidaily/fulltext.py)
    (out / "copy-request.md").write_text(copy.request(chosen))
    (out / "chosen.json").write_text(json.dumps(chosen, indent=1))
    print(f"copy request: {out / 'copy-request.md'} ({len(chosen)} stories); answer into {out / 'copy.json'}")
    return 0


def second_pass(chosen):
    """E021: the independent check on the copy that passed; its rejections go to state/second-pass.json."""
    from . import desk
    checked = sum(1 for s in chosen if s.get("copy_status") == "ok")
    rejected, log = copy.second_pass(chosen)
    store = desk._load(desk.STATE / "second-pass.json", {"runs": [], "rejections": []})
    store["runs"] = (store.get("runs") or [])[-199:] + [{"at": desk.now().isoformat(timespec="seconds"), "checked": checked,
                                                        "held": len(rejected),
                                                        "unchecked": sum(1 for s in chosen if s.get("second_pass") == "unchecked")}]
    store["rejections"] = (store.get("rejections") or [])[-(300 - len(log)):] + [dict(r, at=store["runs"][-1]["at"]) for r in log]
    desk._save(desk.STATE / "second-pass.json", store)
    print(f"second pass: {checked} checked, {len(rejected)} held"
          + "".join(f"\n  {r.get('verdict') or 'held ' + r.get('claim', '')}: {r.get('headline', '')[:70]} ({r.get('why', '')})" for r in log))
    return rejected


def copied_cut_line(chosen):
    """The run log's line for the strip_copied step: how many sentences that repeat a source it cut, and from how many stories."""
    cut = [s.get("copied_cut", 0) for s in chosen if s.get("copied_cut")]
    return f"copy: strip_copied cut {sum(cut)} sentences that repeat a source, in {len(cut)} of {len(chosen)} stories"


def rejection_lines(rejected):
    """One line per rejected story with its reasons and the drift class they count under. 192 of 234 rejections on 1 Dec
    2026 were counted as "other" and the CI log said only how many fell back, so nobody could see which check fired."""
    from . import drift
    out = []
    for title, problems in rejected:
        kind = ",".join(sorted(set().union(*(drift.classes(x) for x in problems)))) or "other"
        out.append(f"copy rejected [{kind}]: {str(title)[:60]}: " + " | ".join(str(x)[:140] for x in problems[:3]))
    return out


def finish(args):
    """Check the session's copy against the sources, render the pack and the review page. Posts nothing."""
    from . import desk, render, review
    render.T.USED |= desk.used_photos()
    render.T.BATCH.clear()
    render.T.LAST.update(desk.photo_log())
    out = Path(args.out) / (args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    digest = json.loads((out / "digest.json").read_text())
    chosen = json.loads((out / "chosen.json").read_text())
    reply = out / "copy.json"
    if reply.exists():
        rejected = copy.apply(chosen, json.loads(reply.read_text()))
        desk.rewrite_thin(chosen)  # strong stories with too thin a report get one more writer call, before the second pass reads them
        if copy.switch("second_pass"):
            rejected += second_pass(chosen)
        note = f"copy: {len(chosen) - len(rejected)} written, {len(rejected)} fell back to source headline"
    else:  # no session answered: ship source headlines, flagged for review
        rejected = copy.apply(chosen, [])
        note = "no copy.json; every story uses its source headline"
    # a story whose copy failed or that does not fit its slot stays off the cards
    by_url = {s["url"]: s for s in chosen if s.get("copy_status") == "ok"}
    slots = {k: [by_url[s["url"]] for s in v if s["url"] in by_url] for k, v in digest["slots"].items()}
    files = render.pack(slots, out / "pack")
    # the ranked slots stay as prepare wrote them, so finish can run again. "final" is written after the cards,
    # so each story keeps the photo, logo and credit its card was rendered with: written before, the queue step
    # resolved them again, the card's photo was already "used", and the detail slide and credit line got
    # another photo or none (two posts held on 2026-11-26 for "photo without a credit line").
    digest["final"], digest["copy_note"], digest["copy_rejected"] = slots, note, rejected
    # which model wrote what, and how often the writer's own checks rejected it: state/metrics.json (drift.py)
    if reply.exists():
        from . import drift
        models = sorted({s.get("copy_model") or "unrecorded" for s in chosen})
        print(f"copy models: {', '.join(models)}")
        for line in rejection_lines(rejected):
            print(line)
        # a funnel step of its own: the cut of sentences that repeat a source was 41 to 45% of attempts a day (state/metrics.json,
        # 30 Nov to 2 Dec 2026) and appeared in no run log; the cuts plausibly make the reports "too thin" for pick
        print(copied_cut_line(chosen))
        try:
            desk.note_rejected(chosen, rejected)  # select() does not send these to the writer again for a few hours
        except Exception as e:  # noqa: BLE001  the memory is an extra; the run goes on
            print(f"rejected stories not remembered: {str(e)[:160]}")
        try:
            drift.record_writer(chosen, rejected)
        except Exception as e:  # noqa: BLE001  the monitor never costs the run its posts
            print(f"drift: writer counters not recorded: {str(e)[:160]}")
    (out / "digest.json").write_text(json.dumps(digest, indent=1))
    page = review.write(out, slots, files, note)
    print(note)
    print(f"review: {page}")
    return 0


def _dates(d):
    """Meta's two token dates as one line for the ping log."""
    exp, data = d.get("expires"), d.get("data_access")
    return (f"expires {exp:%Y-%m-%d}" if exp else "never expires") + (f"; data access until {data:%Y-%m-%d}" if data else "")


def main(argv=None):
    p = argparse.ArgumentParser(prog="aidaily")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="fetch, rank, write the digest")
    r.add_argument("--sources", default=DEFAULT_SOURCES)
    r.add_argument("--out", default=HERE / "out")
    r.add_argument("--top", type=int, default=60)
    pr = sub.add_parser("prepare", help="run, then write the copy request")
    pr.add_argument("--sources", default=DEFAULT_SOURCES)
    pr.add_argument("--out", default=HERE / "out")
    pr.add_argument("--top", type=int, default=60)
    f = sub.add_parser("finish", help="check copy.json, render the pack and review page")
    f.add_argument("--out", default=HERE / "out")
    f.add_argument("--date", help="YYYY-MM-DD, default today UTC")
    sv = sub.add_parser("serve", help="the local share desk on 127.0.0.1")
    sv.add_argument("--port", type=int, default=8742)
    d = sub.add_parser("daily", help="prepare, write copy with a no-tool model call, finish, queue a carousel")
    d.add_argument("--sources", default=DEFAULT_SOURCES)
    d.add_argument("--out", default=HERE / "out")
    d.add_argument("--top", type=int, default=60)
    n = sub.add_parser("notify", help="open the veto issue for queued posts that have none")
    pb = sub.add_parser("publish", help="publish queued posts whose veto window has passed")
    pb.add_argument("--dry", action="store_true")
    en = sub.add_parser("engage", help="answer new comments on recent posts")
    en.add_argument("--dry", action="store_true")
    rl = sub.add_parser("reel", help="the daily recap Reel (switch growth.daily_reel): stage due, build or send")
    rl.add_argument("stage", choices=["due", "build", "send"])
    lv = sub.add_parser("live-verify", help="read back the media each platform serves for new posts and check it against the render (switch growth.live_verify)")
    lv.add_argument("--dry", action="store_true", help="report only, whatever the age of the check")
    lv.add_argument("--post", default="", help="only this post id")
    wd = sub.add_parser("withdraw", help="take a post down from the mirrored platforms (owner's request); dry run unless --delete")
    wd.add_argument("post")
    wd.add_argument("--delete", action="store_true")
    wd.add_argument("--correction", default="", help="delete only the correction replies with this key (corrections-push)")
    wd.add_argument("--only", default="", help="comma-separated platforms to touch (e.g. telegram); empty = every copy")
    sh = sub.add_parser("shorts", help="YouTube Shorts (switch growth.shorts): stage due, run, or render a post locally")
    sh.add_argument("stage", choices=["due", "run", "render"])
    sh.add_argument("post", nargs="?", help="render: the queue id")
    sh.add_argument("out", nargs="?", help="render: the MP4 to write")
    sh.add_argument("--auto", action="store_true", help="render: the autoshort look (voiced, picture-led) as `run` builds it when narration is on; never uploads")
    vd = sub.add_parser("videodesk", help="the video desk (read-only): scan the official videos of the last hours, ranked by news value")
    vd.add_argument("stage", choices=["scan"])
    vd.add_argument("--hours", type=int, default=24)
    vd.add_argument("--top", type=int, default=15)
    vd.add_argument("--out", default="", help="also write the report to this file")
    tr = sub.add_parser("trial", help="Instagram trial Reels (switch growth.trial_reels): stage due, build or send; render a sample locally")
    tr.add_argument("stage", choices=["due", "build", "send", "render"])
    tr.add_argument("post", nargs="?", help="render: the queue id")
    tr.add_argument("out", nargs="?", help="render: the MP4 to write")
    tr.add_argument("--voice", choices=["on", "off"], default=None, help="render: force the voiced or the silent design (default: the voice selector decides)")
    vb = sub.add_parser("voiced-brief", help="the voiced 60-90 s brief (switch growth.voiced_video): pick the stories, or render a preview; never uploads")
    vb.add_argument("stage", choices=["pick", "preview"])
    vb.add_argument("ids", nargs="*", help="preview: queue ids, best first (default: the picked stories)")
    vb.add_argument("--out", default="voiced-brief", help="preview: the folder for brief.mp4, info.json and metadata.json")
    vb.add_argument("--floor", type=float, default=None, help="score floor (default: social_min_score)")
    vb.add_argument("--scripts", default=None, help="preview: an earlier info.json whose scripts are reused (no new text to write)")
    vb.add_argument("--day", default=None, help="preview: the brief's date, YYYY-MM-DD (default: today)")
    qg = sub.add_parser("qa", help="the pre-publish QA gate (growth.qa_gate): judge every queued post that would go to a platform and has no current verdict")
    qg.add_argument("--due", action="store_true", help="only say whether a post waits for a verdict (exit 0) or none does (exit 1); no model, no network")
    sub.add_parser("insights", help="weekly numbers from every connected platform, weights and learned timing")
    so = sub.add_parser("seo", help="audit a built site directory for Google News, Discover and Search")
    so.add_argument("dir", nargs="?", default="_site")
    gp = sub.add_parser("games-post", help="the daily games post for Threads, Bluesky, Telegram and Facebook (switch growth.games_post); --send posts it once a day")
    gp.add_argument("--send", action="store_true")
    nl = sub.add_parser("newsletter", help="the daily BoardRead email through Buttondown (switch growth.newsletter); --send sends it once a day")
    nl.add_argument("--send", action="store_true")
    tp = sub.add_parser("telegram-pin", help="print the Telegram pinned post; --send posts it silently and pins it")
    tp.add_argument("--send", action="store_true")
    bp = sub.add_parser("bsky-pin", help="print the Bluesky pinned post (and the Threads one, which is pinned by hand); --send posts and pins it on Bluesky")
    bp.add_argument("--send", action="store_true")
    ix = sub.add_parser("indexnow", help="after a deploy: send the pages new since LIVE_SITEMAP to IndexNow (Bing, Yandex)")
    ix.add_argument("dir", nargs="?", default="_site")
    ix.add_argument("live", nargs="?", default="live-sitemap.xml")
    bf = sub.add_parser("bsky-feed", help="write bsky-feed.json (the Bluesky custom feed's post list) into DIR")
    bf.add_argument("dir", nargs="?", default="_site")
    bg = sub.add_parser("bsky-feed-record", help="print, or with --send write, the Bluesky feed generator record")
    bg.add_argument("host", help="the Worker's hostname, e.g. feed.boardread.news")
    bg.add_argument("--send", action="store_true")
    sub.add_parser("benchmark", help="weekly peer numbers from public pages into state/benchmark.json and the Monday file (E120)")
    sub.add_parser("feeds", help="daily read of about 10 Bluesky business feeds: does a BoardRead post appear (E084)")
    sub.add_parser("token", help="extend the Instagram token, warn before it expires")
    sub.add_parser("markets", help="refresh state/markets.json from the official sources (never fails)")
    pr = sub.add_parser("promises", help="the promise ledger: new claims from recent posts, due claims scored against primary data (growth.promises)")
    pr.add_argument("--days", type=int, default=3, help="read posts published in the last N days (backfill: 7)")
    pr.add_argument("--resolve-only", action="store_true")
    pr.add_argument("--extract-only", action="store_true")
    sub.add_parser("site", help="build the news pages into _site/, the status page included")
    st = sub.add_parser("status", help="write status.json and the status page into DIR")
    st.add_argument("dir")
    sw = sub.add_parser("sourcewatch", help="nightly: re-fetch the pages of the last 72 h of articles and flag a changed source")
    sw.add_argument("--ack", metavar="POST_ID", help="the change was harmless: clear its flag")
    sub.add_parser("history", help="recompute state/history.json (every article's dated versions) from the full git history")
    sd = sub.add_parser("source-diff", help="newsroom diff: fill source_diffs on the last DAYS days of posts (and make the cards)")
    sd.add_argument("--days", type=int, default=7)
    sd.add_argument("--id", action="append", help="only this post (repeatable)")
    sd.add_argument("--force", action="store_true", help="redo posts that already have a record")
    sd.add_argument("--cards", metavar="DIR", help="write each share card (diff.jpg) into DIR/<post id>/")
    tk = sub.add_parser("tokens", help="token-refresh.yml: renew one token (Threads, Instagram, the Facebook Page token), check the YouTube refresh token and SECRETS_PAT")
    tk.add_argument("which", choices=["threads", "instagram", "facebook", "youtube", "pat"])
    sr = sub.add_parser("selfrun", help="the desk's own log: the weekly digest, or lines from a step that could not write state itself")
    sr.add_argument("action", choices=["digest", "log"])
    sr.add_argument("--events", default="", help="log: the JSON list of {kind, source, what}")
    sub.add_parser("corrections-push", help="carry new corrections to Bluesky, Threads, Telegram and Instagram (desk.json propagate_corrections)")
    co = sub.add_parser("corrections", help="the approval gate for correction replies: list the drafts, approve or reject one")
    co.add_argument("action", choices=["list", "approve", "reject"])
    co.add_argument("id", nargs="?", help="approve/reject: the draft id that `corrections list` shows")
    co.add_argument("--by", default="manager", help="who decided, recorded with the decision")
    he = sub.add_parser("health", help="check what needs the owner; open, update or close the one health issue")
    he.add_argument("--weekly", action="store_true", help="the Monday report issue instead")
    qe = sub.add_parser("quality-eval", help="the real writer on the golden stories and the known failures; pass rate, holds and lengths to state/quality-eval.json")
    qe.add_argument("--model", help="a model ID to compare (default: the pinned one); recorded, never the baseline")
    qe.add_argument("--set-baseline", action="store_true", help="this run of the pinned model becomes the baseline")
    qe.add_argument("--out", help="also write the report here")
    qe.add_argument("--if-changed", action="store_true", help="only when the prompt or model differs from the last pinned run (E022)")
    qe.add_argument("--full", nargs="?", const="", default=None, metavar="DIR",
                    help="replay the whole-text inputs kept on this Mac (default ~/agents/projects/loopbrief-desk-fixtures/golden); "
                         "written to state/quality-eval-full.json, apart from the CI runs and their baseline")
    sub.add_parser("drift", help="print the writer-quality numbers for the latest day against the 7 days before it")
    rd = sub.add_parser("redirects", help="write meta-refresh stubs for the old address (keremozdemir.de/news/...) into DIR")
    rd.add_argument("dir")
    sub.add_parser("ping", help="check the Instagram token: account name and publishing quota")
    cp = sub.add_parser("crosspost", help="send posts already live on Instagram to the switched-on platforms")
    cp.add_argument("ids", nargs="+", help="post ids, e.g. 2026-11-26-1446-2")
    pb2 = sub.add_parser("provenance-backfill", help="trace the figures of the last DAYS days of articles (switch growth.provenance)")
    pb2.add_argument("--days", type=int, default=7)
    pb2.add_argument("--dry", action="store_true", help="count only, write nothing")
    dl = sub.add_parser("delete", help="take posts down from Instagram by queue id: stories through the API, feed posts marked for the owner to delete in the app")
    dl.add_argument("ids", nargs="+")
    dl.add_argument("--confirmed", action="store_true",
                    help="the owner deleted these feed posts in the app: check each permalink logged out and mark the record deleted")
    args = p.parse_args(argv)
    # the Action logs are public: nothing this run prints may carry a secret, whatever printed it
    from . import redact
    if not isinstance(sys.stdout, redact.Stream):
        sys.stdout, sys.stderr = redact.Stream(sys.stdout), redact.Stream(sys.stderr)
    if args.cmd == "serve":
        from . import server
        server.serve(args.port)
        return 0
    if args.cmd == "delete":
        from . import desk, withdraw
        from .instagram import Client
        c = Client()
        failed = 0
        for pid in args.ids:
            path = desk.QUEUE / pid / "post.json"
            if not path.exists():
                print(f"{pid}: no such post")
                failed += 1
                continue
            post = desk._load(path, {})
            # one refused id must not stop the others; a feed post is never sent a DELETE (Meta refuses it): it is marked
            # and the owner gets the alarm below with the permalink and the step
            try:
                state, lines = withdraw.instagram_takedown(post, c, confirmed=args.confirmed)
            except Exception as e:  # noqa: BLE001
                state, lines = "failed", [f"{pid}: takedown failed: {str(e)[:200]}"]
            desk._save(path, post)
            for line in lines:
                print(line)
            if state != "done":
                failed += 1
                # a GitHub annotation on a failed run: the run's e-mail and the Actions page carry the permalink and the step
                print(f"::error title=Instagram takedown needed for {pid}::{lines[-1] if lines else 'see the log'}")
        return 1 if failed else 0
    if args.cmd == "crosspost":
        from . import desk
        wanted = set(args.ids)
        for post, path in desk.posts():
            if post["id"] not in wanted:
                continue
            wanted.discard(post["id"])
            # only what Instagram already carries: the other platforms mirror the feed, never lead it
            if post.get("status") != "published" or post.get("kind") in desk.NO_CROSSPOST:
                print(f"{post['id']}: not a published feed post, skipped")
                continue
            desk._cross_post(post, path)
        for pid in sorted(wanted):
            print(f"{pid}: no such post")
        return 0
    if args.cmd == "ping":
        from .instagram import Client
        c = Client() if os.environ.get("IG_TOKEN") else None
        if os.environ.get("IG_TOKEN"):
            print(f"account: @{c.own_username()}; quota: {c.quota()}")
            try:
                print(f"instagram token: {_dates(c.token_expiry())}")
            except Exception as e:  # noqa: BLE001
                print(f"instagram token: expiry unknown ({str(e)[:160]})")
        from . import platforms
        for name, cls in platforms.CLIENTS.items():
            try:
                client = cls()
            except platforms.Missing:
                print(f"{name}: no secrets")
                continue
            if not hasattr(client, "check"):
                print(f"{name}: secrets set, no check yet")
                continue
            try:
                print(f"{name}: {client.check()}")
            except Exception as e:  # noqa: BLE001  report every platform, not only the first broken one
                print(f"{name}: FAILED {e}")
            if hasattr(client, "token_expiry"):
                try:
                    print(f"{name} token: {_dates(client.token_expiry())}")
                except Exception as e:  # noqa: BLE001
                    print(f"{name} token: expiry unknown ({str(e)[:160]})")
        # the weekly insights read of the newest Facebook post, so a failing field or permission shows without a
        # weekly run (reads only)
        from . import desk, insights
        fb = next((p for p, _ in sorted(desk.posts(), key=lambda x: ((x[0].get("platforms") or {}).get("facebook") or {}).get("at", ""),
                                         reverse=True) if ((p.get("platforms") or {}).get("facebook") or {}).get("id")), None)
        if fb and os.environ.get("FB_PAGE_TOKEN"):
            try:
                fbi = insights.Facebook()
                print(f"facebook insights ({fb['id']}): {fbi.fetch(fb)}" + "".join(f"; {n}" for n in fbi.notes))
            except Exception as e:  # noqa: BLE001
                print(f"facebook insights ({fb['id']}): FAILED {str(e)[:240]}")
        return 0
    if args.cmd == "reel":
        from . import reel
        if args.stage == "due":
            ok, why = reel.due()
            print("reel due" if ok else f"reel not due: {why}")
            return 0 if ok else 1  # the workflow runs the next stages only on 0
        if args.stage == "build":
            return 0 if reel.build() else 1
        reel.send()
        return 0
    if args.cmd == "trial":
        from . import trialreel
        if args.stage == "due":
            ok, why = trialreel.due()
            print("trial due" if ok else f"trial not due: {why}")
            return 0 if ok else 1
        if args.stage == "build":
            return 0 if trialreel.build() else 1
        if args.stage == "render":  # a local sample: builds the video and its caption, never posts
            import json as _json
            from . import desk as _desk
            post = _json.loads((_desk.QUEUE / args.post / "post.json").read_text())
            rec = trialreel.build(out=args.out or f"{args.post}-trial.mp4", post=post, narrate=None if args.voice is None else args.voice == "on")
            print(args.out or f"{args.post}-trial.mp4", rec["caption"][:80] if rec else "")
            return 0 if rec else 1
        trialreel.send()
        return 0
    if args.cmd == "live-verify":
        from . import desk, liveverify
        got = desk.step("live verify", liveverify.run, dry=args.dry, only=args.post or None)
        if got is None and not liveverify.enabled():
            print("live verify: switched off (desk.json growth.live_verify)")
        return 0
    if args.cmd == "withdraw":
        from . import withdraw
        rows = (withdraw.correction(args.post, args.correction, delete=args.delete) if args.correction
                else withdraw.run(args.post, delete=args.delete, only={x.strip() for x in args.only.split(",") if x.strip()} or None))
        return 1 if any(r[3].startswith("NOT deleted") and r[0] != "youtube" for r in rows) else 0
    if args.cmd == "voiced-brief":
        from . import desk as _desk, voicedbrief
        posts = [p for p, _ in _desk.posts()]
        if args.stage == "pick":
            picked = voicedbrief.pick(posts, voicedbrief.STORIES + 2, floor=args.floor)
            for p in picked:
                print(p["id"], p.get("score"), p["headlines"][0][:80])
            return 0 if picked else 1
        ids = args.ids or [p["id"] for p in voicedbrief.pick(posts, voicedbrief.STORIES + 2, floor=args.floor)]
        from datetime import datetime as _dt
        day = _dt.strptime(args.day, "%Y-%m-%d").replace(tzinfo=_desk.now().tzinfo) if args.day else None
        mp4, info = voicedbrief.preview(ids, args.out, scripts_from=args.scripts, day=day)
        print(mp4, f"{info['seconds']} s, {info['chars']} characters", "problems: " + "; ".join(info["problems"]) if info["problems"] else "audit clean")
        return 1 if info["problems"] else 0
    if args.cmd == "shorts":
        from . import shorts
        if args.stage == "due":
            ok, why = shorts.due()
            print("shorts due" if ok else f"shorts not due: {why}")
            return 0 if ok else 1  # the workflow installs ffmpeg and runs only on 0
        if args.stage == "render":  # local samples: renders, never uploads
            import json as _json
            from . import desk as _desk
            post = _json.loads((_desk.QUEUE / args.post / "post.json").read_text())
            if True:  # the old reelcard look is never rendered for a story (8 Dec 2026)
                from . import autoshort
                info = {}
                out, credit = autoshort.build(post, args.out or f"{args.post}-short.mp4", info=info)
                _json.dump(dict(info, id=args.post, headline=post["headlines"][0]), open(str(out) + ".json", "w"), indent=1)
                print(out, credit)
                return 0
            out, _ = shorts.build(post, args.out or f"{args.post}-short.mp4")
            print(out)
            return 0
        shorts.run()
        return 0
    if args.cmd in ("benchmark", "feeds"):
        from . import benchmark, desk
        try:
            (benchmark.run_benchmark if args.cmd == "benchmark" else benchmark.check_feeds)()
            benchmark.refresh_report(desk.HERE / "reports" / f"week-{desk.now():%Y-%m-%d}.md")
        except Exception as e:  # noqa: BLE001  a public page that changed must not fail the desk's workflows
            print(f"{args.cmd}: not recorded ({e!r})")
        return 0
    if args.cmd == "markets":
        from . import markets
        try:
            m = markets.load(live=True)
            print("markets:", ", ".join(f"{k} {v[-1][0]}" for k, v in sorted((m or {}).get("series", {}).items())) or "nothing")
        except Exception as e:  # noqa: BLE001 (the markets data must never fail a workflow; the last good file stays)
            print(f"markets: not refreshed ({e!r})")
        return 0
    if args.cmd == "promises":
        from . import promises
        try:
            return promises.run(args.days, args.resolve_only, args.extract_only)
        except Exception as e:  # noqa: BLE001 (the ledger must never fail a workflow; the last good file stays)
            print(f"promises: not run ({e!r})")
            return 0
    if args.cmd == "site":
        from . import site, status
        out = site.build(page_cards=True)
        try:
            status.write(out / "status")
        except Exception as e:  # noqa: BLE001  the news pages ship even if the status page cannot be made
            print(f"::error title=Status page::status page failed: {type(e).__name__}: {str(e)[:200]}")
        return 0
    if args.cmd == "status":
        from . import status
        status.write(args.dir)
        return 0
    if args.cmd == "quality-eval":
        from . import quality
        if args.if_changed and not args.model and quality.measured():
            print(f"quality-eval: prompt and model unchanged since the last run ({quality.prompt_hash()}), nothing to do")
            return 0
        if args.full is not None:
            folder = Path(args.full or quality.FULL)
            if not any(folder.glob("g*.json")):
                print(f"quality-eval --full: no inputs in {folder} (scripts/freeze_golden.py writes them)")
                return 1
            report = quality.run(args.model, False, path=quality.desk.STATE / "quality-eval-full.json", golden=quality.load_golden(folder))
        else:
            report = quality.run(args.model, args.set_baseline)
        text = json.dumps(report, indent=1, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(text + "\n")
        print(f"quality-eval: model {report['model']} (served {', '.join(report['served']) or 'unknown'}, cli {report['cli']}): "
              f"{report['passed']}/{report['total']} pass, median report {report['median_report_words']} words, "
              f"holds {({k: v for k, v in report['holds'].items() if v})}")
        for r in report["stories"]:
            if not r["passed"]:
                print(f"  {r['id']} held: {'; '.join(r['problems'])[:200] or r['status']}")
        return 1 if report["errored"] else 0
    if args.cmd == "videodesk":
        from . import desk, videodesk
        log = []
        found = videodesk.scan(desk.now(), args.hours, log)
        text = videodesk.report(found, log, args.hours, args.top)
        print(text, end="")
        if args.out:
            Path(args.out).write_text(text)
        return 0
    if args.cmd == "drift":
        from . import desk, drift
        rows = [p for p, _ in desk.posts()]
        day = drift.judged_day(rows, desk.now())
        today, base, msgs = drift.evaluate(rows, day)
        print(json.dumps({"day": day, "today": today, "baseline": base, "alarms": msgs}, indent=1))
        return 0
    if args.cmd == "history":
        from . import history
        try:
            ledger = history.refresh()
        except (RuntimeError, OSError) as e:
            print(f"history: {e}")
            return 1
        print(f"history: {len(ledger)} changed article(s), {sum(len(v) - 1 for v in ledger.values())} change(s) in state/history.json")
        return 0
    if args.cmd == "sourcewatch":
        from . import sourcewatch
        if args.ack:
            sourcewatch.ack(args.ack)
            return 0
        st = tdm.refresh(tdm.source_domains(load_sources(DEFAULT_SOURCES)))
        print(f"tdm: {len(tdm.declared_domains(st))} of {len(st)} domains on record reserve text and data mining: "
              + (", ".join(sorted(tdm.declared_domains(st))) or "none")
              + f"; {len(tdm.reserved_domains(st)) - len(tdm.declared_domains(st))} more refused the check and are treated as "
              + "reserved (tried again tomorrow): " + (", ".join(sorted(tdm.reserved_domains(st) - tdm.declared_domains(st))) or "none")
              + f"; {len(tdm.unreadable_domains(st) - tdm.reserved_domains(st))}"
              + " official source(s) that refused are still used")
        flags = sourcewatch.run()
        for f in flags:
            print(f"sourcewatch: {f['post']} {f['kind']} at {f['url']}: {f['detail']}")
        print(f"sourcewatch: {len(flags)} new flag(s), {len(sourcewatch.open_flags())} open")
        return 0
    if args.cmd == "source-diff":
        from datetime import timedelta
        from . import desk, diff
        cut = desk.now() - timedelta(days=args.days)
        rows = [(p, path) for p, path in desk.posts() if p.get("kind") != "story" and p.get("status") not in ("deleted", None)
                and (desk._stamp(p.get("created", "")) or cut) >= cut]
        done = diff.backfill(rows, force=args.force, only=set(args.id or []))
        for pid, status in done:
            print(f"source-diff: {pid} {status}")
            if args.cards and status == "differ":
                post = next(p for p, _ in rows if p["id"] == pid)
                out = Path(args.cards) / pid
                out.mkdir(parents=True, exist_ok=True)
                print(f"source-diff: card {out / diff.render_card(post, out)}")
        print(f"source-diff: {len(done)} post(s) checked, {sum(1 for _, s in done if s == 'differ')} with a difference")
        return 0
    if args.cmd == "corrections":
        from . import corrections_push as cp
        if args.action == "list":
            rows = cp.list_drafts()
            for k, d in rows:
                print(f"{k}  post {d['post']}  drafted {d.get('created', '')}\n  headline: {d.get('headline', '')}")
                for ch, text in (d.get("channels") or {}).items():
                    print(f"  {ch}: {text}")
            print(f"corrections: {len(rows)} draft(s) waiting for approval")
            return 0
        if not args.id:
            p.error(f"corrections {args.action} needs a draft id")
        try:
            d = cp.decide(args.id, args.action, by=args.by)
        except KeyError:
            print(f"corrections: no draft {args.id}; `python3 -m aidaily corrections list` shows the ids")
            return 1
        verb = "approved" if args.action == "approve" else "rejected"
        print(f"corrections: {args.id} for {d['post']} {verb} by {args.by}"
              + ("; recorded, but only a draft whose text is the fixed template is ever sent" if verb == "approved" else "; it will not be sent"))
        return 0
    if args.cmd == "qa":
        from . import qa
        if args.due:
            return 0 if qa.pending() else 1
        qa.run()  # never fails its run: a post the judge could not look at simply stays unsent
        return 0
    if args.cmd == "tokens":
        from . import tokens
        run = {"threads": tokens.threads, "instagram": tokens.instagram, "facebook": tokens.facebook,
               "youtube": tokens.youtube, "pat": tokens.github_pat}[args.which]
        return run()
    if args.cmd == "selfrun":
        from . import selfrun
        if args.action == "log":
            print(f"selfrun: {selfrun.add_json(args.events)} line(s) logged")
        else:
            d = selfrun.digest()
            print(f"selfrun: digest {d['week_to']}: {len(d['self_healed'])} mended, {len(d['failed'])} failed, {len(d['open_now'])} open")
        return 0
    if args.cmd == "corrections-push":
        from . import corrections_push
        # a refusal is stored on the post and retried by the next run; the run turns red so the owner hears of it (Facebook
        # refused every correction for want of its secrets and the job stayed green, 28 Dec 2026)
        return 1 if any(r[2].startswith("failed") for r in corrections_push.run()) else 0
    if args.cmd == "health":
        from . import status
        # health never fails its run: a red run is an e-mail, and the issue is the one channel for problems
        try:
            if args.weekly:
                from . import instagram, platforms
                dates = {}
                for name, make in (("instagram", instagram.Client), ("facebook", platforms.Facebook)):
                    try:
                        dates[name] = make().token_expiry()
                    except Exception as e:  # noqa: BLE001  the report goes out without Meta's date
                        print(f"{name} token date unavailable: {str(e)[:160]}")
                status.weekly(meta_expiry=dates)
            else:
                try:
                    from . import drift
                    drift.record()
                except Exception as e:  # noqa: BLE001  the day's numbers are an extra; the alarm below does not need them
                    print(f"drift: day not recorded: {str(e)[:160]}")
                status.health(live_site=status.live_status())
        except Exception as e:  # noqa: BLE001
            print(f"health check crashed: {str(e)[:200]}")
        return 0
    if args.cmd == "seo":
        from . import seo, site
        return seo.main(args.dir, site.SITE)
    if args.cmd == "games-post":
        from . import games_post
        games_post.run(send=args.send)
        return 0
    if args.cmd == "newsletter":
        from . import newsletter
        newsletter.run(send=args.send)
        return 0
    if args.cmd == "telegram-pin":
        from . import distribution
        distribution.pin(send=args.send)
        return 0
    if args.cmd == "provenance-backfill":
        from . import provenance
        print(json.dumps(provenance.backfill(args.days, write=not args.dry)))
        return 0
    if args.cmd == "bsky-pin":
        from . import distribution
        distribution.bsky_pin(send=args.send)
        if not args.send:
            print("\nThreads (post and pin it in the app; the Threads API docs show no pin):\n" + distribution.threads_pin_text())
        return 0
    if args.cmd == "indexnow":
        from . import indexnow, site
        return indexnow.main(args.dir, args.live, site.SITE)
    if args.cmd == "bsky-feed":
        from . import distribution
        distribution.write_skeleton(args.dir)
        return 0
    if args.cmd == "bsky-feed-record":
        from . import distribution
        distribution.publish_generator(args.host, send=args.send)
        return 0
    if args.cmd == "redirects":
        from . import site
        site.redirects(args.dir)
        return 0
    if args.cmd in ("daily", "notify", "publish", "engage", "insights", "token"):
        from . import desk
        if args.cmd == "daily":
            return daily(args)
        if args.cmd == "notify":
            desk.notify()
            return 0
        if args.cmd == "publish":
            desk.publish(dry=args.dry)
            return 0
        if args.cmd == "engage":
            desk.engage(dry=args.dry)
            return 0
        if args.cmd == "insights":
            from . import insights
            report = insights.run()
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                    f.write(insights.summary_md(report))
            return 0
        desk.token_check()
        return 0
    return {"run": lambda a: run(a) and 0, "prepare": prepare, "finish": finish}[args.cmd](args)


def sport_lane(args, out, stories):
    """The sport section: its own pick, its own copy call, queued on the web tier only. Sport never reaches a social channel."""
    from . import desk
    picked = desk.select(stories, lane="sport")
    if not picked:
        print("no sport article above the bar this run")
        return 0
    lane = out / "sport"
    lane.mkdir(exist_ok=True)
    for s in picked:
        s["lane"] = "sport"
    (lane / "digest.json").write_text(json.dumps({"generated": datetime.now(timezone.utc).isoformat(), "slots": {"top": picked}}, indent=1))
    fulltext.gather(picked)
    (lane / "copy-request.md").write_text(copy.request(picked, lane="sport"))
    (lane / "chosen.json").write_text(json.dumps(picked, indent=1))
    try:
        (lane / "copy.json").write_text(json.dumps(copy.ask_claude((lane / "copy-request.md").read_text()), indent=1))
    except Exception as e:  # noqa: BLE001  without copy every article falls back and queue refuses it
        print(f"sport copy step failed: {e}")
    args.date = f"{out.name}/sport"
    args.out = out.parent
    finish(args)
    desk.queue(lane)
    return 0


def daily(args):
    """One run of the desk, hourly: fetch, keep the important stories not posted yet, write their copy with
    a no-tool model call, render, queue. Nothing here posts; publishing is a separate step after the veto window."""
    from . import desk
    if desk.paused():
        print("paused: no run")
        return 0
    out = run(args)
    digest = json.loads((out / "digest.json").read_text())
    from . import entities
    with entities.patient(), entities.keep_answers(desk.STATE / "pictures.json"):   # this run's lookups are read back by the next ones
        _daily(args, desk, out, digest)
    return 0


def _daily(args, desk, out, digest):
    try:
        desk.scheduled_stories()
    except Exception as e:  # noqa: BLE001  the story slots are extras; the news below must still run
        print(f"scheduled stories failed: {e}")
    try:
        from . import aboutstories
        aboutstories.seed(desk.QUEUE, desk.MEDIA, desk.now, desk._save)  # one-off: the three About stories, queued once
    except Exception as e:  # noqa: BLE001  an extra, never in the news's way
        print(f"about stories failed: {e}")
    try:
        desk.data_carousel()
    except Exception as e:  # noqa: BLE001  same: an extra, never in the news's way
        print(f"data carousel failed: {e}")
    try:
        from . import tolls
        tolls.update_articles(digest["stories"])  # a repeat with a higher death toll updates the article, it is not a new post
    except Exception as e:  # noqa: BLE001  an extra, never in the news's way
        print(f"toll update failed: {e}")
    picked = desk.select(digest["stories"])
    if picked:
        business_lane(args, out, digest, picked)
    else:
        print("no new story above the bar this run")
    try:
        sport_lane(args, out, digest.get("sport", []))
    except Exception as e:  # noqa: BLE001  the sport section is an extra; it must never fail the business run
        print(f"sport lane failed: {e}")
    try:
        late = desk.late_pictures()
        if late:
            print(f"pictures added to {len(late)} earlier story(ies): {', '.join(late)}")
    except Exception as e:  # noqa: BLE001  an extra, never in the news's way
        print(f"late pictures failed: {e}")
    try:
        from . import qa
        qa.run()  # the pre-publish QA gate: every post queued above is looked at once, while the cards and the model are here
    except Exception as e:  # noqa: BLE001  the gate keeps a post unsent when it cannot look; it never stops the day
        print(f"qa gate failed: {e}")


def business_lane(args, out, digest, picked):
    from . import desk
    # the model only sees stories that will be posted, so an hourly run costs one short call
    digest["slots"] = {"top": picked}
    (out / "digest.json").write_text(json.dumps(digest, indent=1))
    # primary-source facts for the top few stories (switch growth.enrich); a failure leaves every story as it was
    if desk.growth("enrich"):
        try:
            from . import enrich
            ctx = enrich.live_ctx()
            done = enrich.run(picked, ctx)
            print(f"enrich: {len(done)} tried, {sum(1 for s in picked if s.get('enrich'))} of {len(picked)} picked stories carry primary facts; {'; '.join(ctx.notes[:4])}")
        except Exception as e:  # noqa: BLE001
            print(f"enrich step failed: {e}")
    # release-day comparison tiles for the card renderers (state/release-cards.json, aidaily/releases.py); a failure changes nothing
    if desk.growth("release_cards"):
        try:
            from . import releases
            made = releases.run()
            print(f"releases: {len(made)} new comparison card(s){': ' + ', '.join(c['key'] for c in made) if made else ''}")
        except Exception as e:  # noqa: BLE001
            print(f"releases step failed: {e}")
    # revision receipts: the first print and later vintages of US payrolls, CPI, GDP and retail sales from ALFRED (state/revisions.json,
    # aidaily/revisions.py); a failure changes nothing
    if desk.growth("revisions"):
        try:
            from . import revisions
            made = revisions.run()
            print(f"revisions: {len(made)} new receipt(s){': ' + ', '.join(c['key'] for c in made) if made else ''}")
        except Exception as e:  # noqa: BLE001
            print(f"revisions step failed: {e}")
    # "Last time": once a UTC day from growth.last_time_hour, at most one card (aidaily/lasttime.py); a failure changes nothing
    if desk.growth("last_time"):
        try:
            from . import lasttime
            if lasttime.due():
                made = lasttime.run()
                print(f"lasttime: {made['claim'] if made else 'no card today'}")
            if desk.growth("last_time_ig"):
                lasttime.queue_pending()
        except Exception as e:  # noqa: BLE001
            print(f"lasttime step failed: {e}")
    fulltext.gather(picked)
    (out / "copy-request.md").write_text(copy.request(picked, desk.recent_headlines()))
    (out / "chosen.json").write_text(json.dumps(picked, indent=1))
    try:
        rows = copy.ask_claude((out / "copy-request.md").read_text())
        (out / "copy.json").write_text(json.dumps(rows, indent=1))
    except Exception as e:  # noqa: BLE001  without copy, every story falls back and queue refuses it
        print(f"copy step failed: {e}")
    args.date = out.name
    finish(args)
    desk.queue(out)
    # the weekly formats (aidaily/formats/schedule.py): rankings, quote and numbers cards, explainers, guides; each behind
    # its own growth switch, after the news is queued so the news always has its places first
    try:
        from .formats import schedule
        schedule.run()
    except Exception as e:  # noqa: BLE001  a format never stops the desk
        print(f"formats step failed: {e}")


if __name__ == "__main__":
    sys.exit(main())
