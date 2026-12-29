# boardread desk

An Instagram account for the business, markets, politics, tech and AI news a consultant or manager needs, run by GitHub Actions. Every hour it fetches 138 news feeds from newsrooms on six continents and ranks the stories. It keeps each relevant story above the importance bar that is under a day old and has not been posted yet. It writes the copy, checks it against the sources, and queues one post per story: a photo card, then a slide with the report. Each run opens one issue in this repository listing its posts. Posts go out 20 minutes apart, the first two hours after queuing, unless the owner vetoes them.

## The day

| Time (UTC) | Workflow | What happens |
|---|---|---|
| every 30 min | `daily` | fetch, rank, keep new important stories, copy, check, render, queue in `queue/<id>/`, open the veto issue |
| every 5 min | `publish` | post the oldest due post, one per run, unless vetoed |
| every 5 min | `engage` | DM the sources to anyone who comments SOURCE; answer other new comments, at most 20 a day |
| Monday 06:00 | `weekly` | pull every platform's numbers; set category weights and learned timing; extend the token |
| Monday, by the tick | `quality-eval` | the real writer on the 12 stories in `tests/fixtures/golden`; pass rate, holds and lengths to `state/quality-eval.json` (also manual) |
| after each run | `site` | rebuild the news site from the published posts |

GitHub may start a scheduled run up to half an hour late.

## Big stories

A story scoring 10.5 or more that four newsrooms reported within 30 minutes (`desk.json` `big_story`, at most two a day; about nine a month) has a place kept for it. So does a story the checker weighs 6 or more out of 10 that four newsrooms have on record, however far apart (from 30 December 2026; three stories of 13 to 29 December would have passed). Both ways share the two a day, and the score floors do not apply to a story in that place. It takes Instagram without waiting for a slot, up to Meta's limit, and reaches the other channels, the Short and the trial Reel without their slots, daily counts, lanes or subject caps. When the usual picture search finds nothing, it takes a licensed picture of the person it names, then of a place it names; with neither, it stays on the website and is sent nowhere. Spacing between sends, blocks, fact checks, the QA gate and licence rules are unchanged. The health check says so if one is still on the website alone after 30 minutes.

## Stopping it

- One post: comment `veto 2` on its run's issue (or `veto 1, 3`, or `veto all`). Only the repository owner's comments count.
- A whole run: close its issue.
- Everything: commit a file named `PAUSED` at the root, or set the repository variable `DESK_PAUSED` to `1`. The repository ships with `PAUSED` in place; deleting it is the go-live step.

## Taking a post down

A wrong post is taken down in two parts. Start with the part the API can do, then the part only the owner can.

1. Stop the next sends: `DESK_PAUSED` to `1`, or `veto` on the run's issue.
2. Run the `withdraw` workflow with the post id, `delete` off first (lists every copy), then on. It deletes the Threads, Bluesky, Telegram and Facebook copies, and counts one as removed only when the platform confirms the delete and a logged-out read agrees or cannot tell. Each slot in `queue/<id>/post.json` gets `removal_check` (`gone` or `unconfirmed`, with the HTTP status or AppView answer). A copy still readable after its delete stays unremoved and the run fails.
3. Instagram: Meta refuses DELETE on feed media through the API ("Unsupported delete request", run 46839456984, 2026-12-02), so the desk never sends it for a feed post. Run the `delete` workflow with the id. It fails on purpose, marks the record `takedown.state = "manual"`, and prints a GitHub error annotation with the permalink and the step (the run's failure e-mail carries it). Open the permalink in the Instagram app, three dots, Delete. A story is deleted through the API when Meta allows it, and falls back to the same manual state.
4. Run `delete` again with `confirmed` on. It reads the permalink logged out, stores the HTTP status in `takedown.permalink_status`, and sets the post `deleted`. HTTP 404 or 410 is proof the post is gone; HTTP 200 is a login wall that cannot tell, and the record says so (`takedown.verdict = "unconfirmed"`). Look at the permalink in a private window once.
5. YouTube: delete the Short in YouTube Studio.

The target is ten minutes from noticing to gone; steps 2 and 3 are the whole of it.

## Watching it

- `/status/` on the site (and `/status/status.json`): last run of every workflow, last post and today's count per platform, cooldowns, the queue, and the last day's errors as HTTP status and platform code. The site rebuilds it at least hourly; if the page says it has not been rebuilt for a while, the desk has stopped.
- One issue, "Desk health: needs attention", opened by the `publish` run when something will not fix itself (a platform rejecting its token, posts stuck, a workflow failing again and again, the tests failing on main, no tick running, the site hours behind). A problem must last 20 minutes first; the issue gets one comment when the list changes and closes itself after 30 clear minutes. Cooldowns and single failed desk runs never open it; one red test run on main does.
- Self-healing: each `publish` run first tries a fixed recovery for the alarms that have one (`aidaily/recover.py`, no model): Instagram silent for 3 hours in the day fills the slot from the site with any photo kind (photo, licence and audit gates kept), a silent platform's expired cooldown is cleared, a game serving yesterday's puzzle gets a site rebuild. Each try, and each Telegram photo sent as an upload because Telegram could not fetch its URL, writes one line to `state/recoveries.json` (time, alarm, action, result).
- Every Monday the `weekly` run opens "Weekly health" with the week's posts per platform, failures and token dates, and closes last week's.
- When something breaks: [docs/runbook.md](docs/runbook.md) (expired tokens, blocks, red CI, a stale site).
- Duplicates: before any send, Instagram, Threads, Facebook and Bluesky are checked for the post already being live, so a lost status commit is recorded and the post stays single. Telegram cannot be read back by a bot; there the marker written before the send is the only guard.

## What keeps it safe

- The two model calls (copy and comment replies) run `claude -p` with no tools, no MCP and no user settings. They read untrusted text and can only return text.
- Fixed code checks that text before anything is public. Every number must appear in the source. Sentences that read as commentary are rejected. A big figure on a card must also appear in its headline or dek. Stories about deaths, violence or abuse are skipped. A reply with a link, a mention, a number missing from the post, or more than 200 characters is dropped.
- The only secret that can post is `IG_TOKEN`, and it can post to one Instagram account. It travels in a request header and is scrubbed from every error message.
- No daily quota. Every story at or above `site_min_score` (8.0), under 24 hours old and carried by a newsroom or lab, is queued in one of two tiers. The most important take Instagram's remaining room for the day (the cap in `state/pace.json`, at most as many as fit the schedule, 45 minutes apart, none more than 2 hours ahead). Every other story is published to the website at once (status `web`). A web story at or above `social_min_score` (8.8) also goes to Bluesky and Threads, one per `publish` run and at least `social_spacing_minutes` (20) apart. Facebook and Telegram only get what Instagram published. An Instagram post that waits longer than 12 hours, for instance through a block, becomes a web story and never goes to Instagram. A story is not posted again within 3 days, even when a later run clusters it under a different link. 20 replies a day.
- It never follows, likes, comments elsewhere or sends DMs: Instagram's terms forbid automated interaction.

## The writer's model

- The model is an explicit ID (`MODEL` in `aidaily/copy.py`); an alias like `sonnet` is not used, and the CLI stays at the version the workflows install (`CLI_VERSION`; a test compares the two). Every call prints `writer call: model=... served=... cli=...` to the run log, and each post's `post.json` carries `copy_model`.
- Drift: each day `aidaily/drift.py` counts the story posts, the share held for each reason (thin report, no dek, voice tells, gaps, fact mismatch, copied run, headline copy), the median report length and the writer's own rejection rate (`state/metrics.json`, key `writer`). The latest day with 8 or more posts is compared with the 7 days before it. Thin up 1.5x (and 5 points), any other reason or the rejection rate doubling (1.5x for the rejection rate), median report down 30%: a `quality-drift` problem in `state/health.json` and, once it lasts 20 minutes, the Desk health issue. `python3 -m aidaily drift` prints the numbers.
- Changing the model: run `quality-eval` (Actions, manual) with `model` set to the candidate. It is recorded as a comparison and never alarms. Read it against the pinned model's run, change `MODEL`, then run it again with `set_baseline` = yes. A pass rate below the baseline is a `quality-drift` problem.

## Growth switches

`desk.json` holds five switches under `growth`, all off. Each can be turned on alone; with all off the posts are what they were.

| Switch | Effect |
|---|---|
| `so_what` | the copy call returns one more field, a one-sentence consequence; fixed checks drop it if it adds a number or name, repeats the headline, gives advice or guesses. Shown on the detail slide under "What it means" and as one caption line |
| `send_prompt` | the closing caption line comes from the six approved `send_prompts`, picked by topic |
| `alt_text` | alt text on each carousel image: the headline on the card, headline and dek on the detail slide |
| `keyword_caption` | the company and person go into the first 125 characters when the headline lacks them; hashtags drop to the topic tag and `#news` |
| `carousel_extended` | Instagram posts get up to four slides instead of two: the card, the report, "The number" (the figure, the sentence that states it, its source; only when the text states a figure) and "Sources" (every newsroom and where the links are). Web-tier posts stay at two |
| `enrich` | for up to three top stories an hour (`state/enrich.json` counts them), `aidaily/enrich.py` reads the primary source behind the story: Eurostat, ECB, BLS, FRED, ONS figures, a regulator or company release the RSS item links, SEC EDGAR filings when `contact_email` is set (SEC refuses a client without one). Facts need two per story, each with its URL, and every number must be in the primary text. The writer may add a "By the numbers" or "Context" section built only from them; the site names and links each source under "Primary sources". With nothing solid found the article is unchanged |
| `daily_reel` | once a day, from `reel_hour` UTC, a 1080x1920 recap video of the day's top five posts, published as a Reel by the `publish` workflow (`aidaily reel due`, `build`, `send`); state in `state/reel.json`; never cross-posted |

`python3 scripts/growth_preview.py` writes `brand/preview/growth.html` with all five on, from real posts, without calling Instagram.

## Growth loop

Each Monday `python3 -m aidaily insights` reads per-post numbers from every connected platform into `post.json` (`metrics`) and writes `state/insights/<week>.json`. Each number is compared with that platform's 30-day median. The results feed three things, each inside fixed limits: category weights for ranking, the Telegram digest hour, and quiet hours for web-tier social posts. When per-post Instagram sends fall, the volume ramp holds. `python3 -m aidaily seo _site` audits a build for Google; the site workflow prints it on every run. Plans, the legal reasoning and the owner's checklists are in `brand/growth/`.

The owner reads one file a week: `reports/week-<date>.md`, written by the Monday `weekly` run and sent as the "Weekly health" issue. It holds three numbers (followers with the change, articles on the site, posts sent), what changed (commits by a person), what is blocked, and a 5-minute list of what only the owner can do. The `weekly_reminders` in `desk.json` go into that list; they no longer open issues of their own.

## Secrets and settings

| Name | Kind | Used by |
|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | secret, from `claude setup-token` | daily, engage |
| `IG_TOKEN` | secret, long-lived Instagram User token | publish, engage, weekly |
| `IG_USER_ID` | secret, the account's Instagram user id | publish, engage, weekly |
| `DESK_PAUSED` | variable, optional | all |

Instagram fetches each JPEG from its raw URL on the `media` branch, which is why the repository is public. A reader who comments SOURCE gets one DM with the story's page; that needs the `instagram_business_manage_messages` permission. The repository is named `news` because GitHub serves it under the owner's Pages domain, keremozdemir.de/news, until the site moves to boardread.news (next section).

## Files

| Path | What it does |
|---|---|
| `scripts/short_crosspost.py` | the hand-run `short-crosspost` workflow: a hand-made Short already on YouTube goes once to Instagram, Threads, Bluesky and Telegram; a dry run by default; `social.json` in the draft release overrides the captions; a failed send stays claimed in `state/short-crossposts.json` |
| `aidaily/feeds.py`, `rank.py` | fetch 138 feeds, cluster items into stories (weighting the words few titles share), score them by newsrooms, recency and hard-news terms |
| `aidaily/copy.py` | the copy prompt and the checks against the source text |
| `aidaily/templates.py`, `render.py` | 1080x1350 cards and the daily cover, rendered by headless Chrome, saved as JPEG |
| `aidaily/desk.py` | queue, publish, replies, token check |
| `aidaily/insights.py` | the weekly numbers from Instagram, Threads, Facebook, Bluesky and Telegram, and the guarded feedback into weights and timing |
| `aidaily/seo.py`, `distribution.py` | the SEO audit of a built site; the Telegram pinned post and the Bluesky custom feed |
| `aidaily/instagram.py` | the Instagram API calls (graph.facebook.com with a unified-login system-user token, v27.0) |
| `aidaily/github.py` | the veto issues |
| `aidaily/status.py` | the status page, `status.json`, the health and weekly issues |
| `aidaily/drift.py`, `quality.py` | the writer-quality drift check and the golden-set eval |
| `aidaily/redact.py` | removes secrets from every saved file and every printed line |
| `desk.json` | caps, window, hashtags, skipped topics |
| `aidaily/site.py`, `assets-site/` | the news site (front page, stories, topics, week, archive, search, static pages, RSS, sitemaps); one address setting, `site_url` |
| `scripts/media.sh` | the `media` branch: one commit of the JPEGs Instagram fetches and the thumbnails the pages show, pruned by age |
| `queue/`, `state/` | every post, reply and weekly number, committed by the workflows |

The front page (`aidaily/views.py`) leads with the main report of the biggest event of the last 24 hours and lists the other stories of that event under it; an event is stories whose headlines share a name and a second name or a word for what happened (`same_event`). "Latest" beside it is the newest stories by publication time.

## Test coverage

`scripts/coverage.py` measures which lines of `aidaily/` the tests run, with the standard library alone. Every CI run merges its four shards and fails below the floor: 83% (measured 83.9% on 2026-11-30, [run](https://github.com/Keremozdemirra/news/actions/runs/46406704786); the per-module table is in each run's summary). Code the tests start in a subprocess is not counted, which is why `__main__.py` and the video tools read low.

The number check has its own golden set: `tests/fixtures/numbers.json`, 279 cases frozen from the 2026-11-26 run by `scripts/golden_numbers.py`. 55 are real (the writer's copy, published posts, the desk's rewrites, a story's own sentence) and must pass. 224 change one number (a digit, tenfold, another scale such as "m" for "bn") and must be caught by name, or write it another way ("bn" for "billion") and must pass.

<details><summary>Coverage by module, 2026-11-30</summary>

{table}

</details>

## Local run

```bash
python3 -m aidaily daily            # needs a logged-in claude CLI; queues locally, posts nothing
python3 -m aidaily publish --dry    # shows what would go out
./check.sh                          # tests, prose, secrets
```

## Moving the site to boardread.news

Two settings in `desk.json` and nothing else decide where the site lives and what the posts print:

| Setting | Now | At the cut-over | What it drives |
|---|---|---|---|
| `site_url` | `https://keremozdemir.de/news` | `https://boardread.news` | every page's links and canonical URLs, the base path (`/news` or none), feeds, sitemaps, og images, the story link in platform posts, DMs and replies (`desk.story_url`) |
| `brand_domain` | `boardread.news` | unchanged | the domain printed on card footers, detail slides, the reel end frame and the reel caption |

Steps, in this order:

1. Porkbun DNS for boardread.news: four `A` records on the apex (185.199.108.153, 185.199.109.153, 185.199.110.153, 185.199.111.153), optionally the four `AAAA` records (2606:50c0:8000::153, 8001::153, 8002::153, 8003::153), and `CNAME www` to `keremozdemir.github.io`. Check against GitHub's Pages custom-domain docs before entering them.
2. Wait until `dig boardread.news` answers from public resolvers.
3. One commit: `site_url` to `https://boardread.news`, add a file named `CNAME` containing `boardread.news` to `assets-site/` (the build copies it to the site root), push. The `site` workflow rebuilds at the root. Then in the repository's Pages settings set the custom domain and tick Enforce HTTPS once the certificate is issued.
4. Old links: with a custom domain on the project, GitHub redirects the old project address. If keremozdemir.de/news/... does not redirect, run `python3 -m aidaily redirects <dir>` after step 3 and publish the `<dir>/news/...` stubs from the keremozdemir.de repository. Feeds cannot be stubbed; subscribers need the new feed URL.
5. Update by hand: the profile links on every platform (`brand/PROFILE.md` lists them), the Bluesky starter pack and the Telegram channel description.

`DESK_SITE_URL=http://localhost:8000 python3 -m aidaily site` builds the same pages for a local address without touching `desk.json`.
