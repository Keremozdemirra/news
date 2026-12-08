# Runbook

What to do when the desk needs a person. Most trouble first shows in one place: the issue "Desk health: needs attention" (opened by the `publish` run after a problem lasts 20 minutes) and `https://boardread.news/status/`.

To stop everything while you look: set the repository variable `DESK_PAUSED` to `1`, or commit a file named `PAUSED` at the root. Remove it to resume.

Store a secret with `gh secret set NAME` and paste the value at the prompt. It never lands in shell history or a file. After any secret change, run the `ping` workflow (`gh workflow run ping.yml --ref main`): it reports what each token reaches and when it expires, and posts nothing.

## A token expired or was rejected

The health issue names the secret ("Threads rejects its credential ... Store a new THREADS_TOKEN"). The platform is paused for 24 hours or until the secret changes, whichever comes first; nothing else stops.

| Secret | How to get a new one |
|---|---|
| `THREADS_TOKEN` | In the Meta app dashboard, make a short-lived Threads token (valid one hour) and exchange it for a long-lived one with `grant_type=th_exchange_token` and the Threads app secret. Make that exchange in Meta's Graph API Explorer or a private terminal; a workflow log is the wrong place for an app secret. A long-lived token lasts 60 days and can be refreshed after 24 hours with `th_refresh_token` (Meta's Threads docs, updated 2025-03-27, read 2026-11-30). Set `token_expiry.threads` in `desk.json` to the new date: the weekly run opens a reminder 10 days before it. |
| `FB_PAGE_TOKEN` | The Page token never expires; its data access does (`ping` prints both dates). Re-authorise the app in Meta's dashboard before the data-access date. Comment and reaction counts need `pages_read_user_content`; reach needs `read_insights`. The token held neither on 2026-11-30. |
| `IG_TOKEN` | A system-user token (no expiry reported). If Meta rejects it, generate a new one for the same system user in Business Settings with the same permissions. Instagram insights at 24 and 72 hours start by themselves once the token holds the insights permission. |
| `BSKY_APP_PASSWORD` | Bluesky, Settings, App passwords: delete the old one, create a new one. |
| `TG_BOT_TOKEN` | @BotFather, `/revoke`, then `/token` for the same bot. |
| `CLAUDE_CODE_OAUTH_TOKEN` | `claude setup-token` on your machine. |
| `SECRETS_PAT` | Lets `token-refresh.yml` (daily) store the renewed `THREADS_TOKEN`, `IG_TOKEN` and `FB_PAGE_TOKEN`. GitHub, Settings, Developer settings, Fine-grained tokens: this repository only, permission Secrets read and write, nothing else, 1 year. The daily run reads the end date GitHub states for it into `token_expiry.secrets_pat` and the health issue warns 14 days ahead; make the new one before then. Without it the daily run logs one line per step and the tokens are renewed by hand as above. |

If a token may have leaked (seen in a log, a file, a commit): revoke it at the platform first, store the new one, and only then clean up where it appeared.

## A platform blocks us

Instagram's rate-limit and block answers (codes 4, 32 and 613, subcode 2207051, "Action is blocked") start a 24-hour cooldown in `state/cooldown.json`. Each block also lowers the daily post cap by one step. Posts stay queued, and anything older than 12 hours moves to the website only. Do nothing for a day. Leave the cooldown file in place: every call during a block deepens it.

Threads, Facebook, Bluesky and Telegram pause the same way, one file each (`state/cooldown-<platform>.json`). Three or more failed sends on one platform in 24 hours, outside a cooldown, open the health issue. If a block repeats daily, lower the pace in `state/pace.json` or `desk.json` before lifting anything.

## A wrong fact went out

First decide: correct the article (the fact was wrong, the story stands) or withdraw it (the story should not be up at all). Either way, stop the next sends at once: set `DESK_PAUSED` to `1` if the post is still queued for more platforms, or comment `veto <n>` on its run's issue.

1. **The record.** Add one entry to `corrections.json` at the root and commit it to main:
   - a correction: `{"id": "<post id>", "time": "<now, ISO 8601 UTC>", "wrong": "<what the article said>", "right": "<what is true>"}`
   - a withdrawal: the same with `"withdrawn": true` and `"right"` saying why it was taken down.
2. **The site** rebuilds within ten minutes (or `gh workflow run site.yml --ref main`). A correction puts a dated "Corrected" note with Was and Now on the article, moves its `dateModified`, and lists it on `/corrections/`. A withdrawal turns the article into a `noindex` notice and takes it out of every list, feed, sitemap and search. Check the article page once it is live.
3. **Social copies.** No platform lets the desk edit a sent post, and nothing posts a correction reply by itself.
   - Withdrawal: run the `withdraw` workflow with the post id, first with `delete` off to list the copies, then on. It deletes the Threads, Bluesky, Telegram and Facebook copies and marks each one removed. Instagram: archive or delete it in the app, or run the `delete` workflow with the id (Meta refuses some posts with code 10; then use the app). YouTube: delete the Short in YouTube Studio.
   - Correction: reply under each copy, in the app, with one line ("Correction: <right>. The article is updated: <link>"). If the wrong fact is in the image or the headline, withdraw the copy instead: a reply under a wrong card travels less far than the card.
4. **Done when** the health issue no longer names the post. Until every copy is gone it says "Withdrawn article ... is still up on ...". For a copy you removed by hand, set `"removed": "<time>"` on that platform's slot in `queue/<id>/post.json` (Instagram: on the post itself; YouTube: on the post's entry under `attempted` in `state/shorts.json`) and commit.
5. Lift `DESK_PAUSED` if you set it.

## CI is red

A red `ci` run on main opens the health issue ("The tests fail on main") until a run on main is green. The desk keeps running the code that failed.

1. Open the run from the issue and read the failing shard.
2. Reproduce locally with `python3 -m unittest discover -s tests`, or one shard with `python3 scripts/ci_tests.py 0 3`.
3. A test that skips because a tool is missing fails CI on purpose. Look at the "Tools the tests need" step first: that install broke.
4. Coverage under the floor (83%) fails the `coverage` job. Add the missing tests; keep the floor where it is.
5. Fix forward on main. Leave the desk's own queue and state commits alone.

A red `audit` run means a pinned dependency has a published advisory (health issue: wf-audit). Run `python3 scripts/audit.py` to see which. Then move the pin with `python3 scripts/pin.py <package> <fixed version>`, paste the output over the old block in `requirements-*.txt`, and run the tests. For the npm CLI, change the version in the workflows' `npm install -g` lines.

## The site is stale

The status page shows its own age and turns red after three hours; the health issue opens at the same point ("The site has not been rebuilt since ...").

1. `gh run list --workflow site.yml --limit 5`. If runs fail at the Pages deploy, one retry is built in; a second miss is a warning, and the next run redeploys.
2. If no site runs appear, the clock has stopped: `gh run list --workflow tick.yml --limit 3`. Start it with `gh workflow run tick.yml --ref main`. GitHub's cron does not fire in this repository; the tick and `tick-restart.yml` are the only clock.
3. A rebuild by hand: `gh workflow run site.yml --ref main`.
4. Nothing watches the clock from outside GitHub. If the tick and its restart both die, only the status page's age shows it.
