# Footage sources for unattended Reels/Shorts, measured 2026-12-11

Scope: which video sources a GitHub Actions job can use without an account, key or browser. Everything below was fetched from this machine (a residential IP) on 2026-12-11 unless marked "not tested". Only HEAD requests and 1 KB byte ranges were made. No account was created, no key entered, no video downloaded. Licensing was not re-examined.

One caveat applies to every row: this machine is not a datacenter. Anything that worked here can still be blocked from a GitHub runner. Only the YouTube question (section 3) has outside evidence on that.

## Findings by question

### 1. Direct MP4/HLS without account, key or browser

- DVIDS (DoD). The official API (api.dvidshub.net/search) returns "No API key was provided" with HTTP 403. The docs say the key comes from a free signup on the DVIDS site (login/signup links on api.dvidshub.net/docs); I did not sign up, so what the form asks for is unverified. The key is bound to a "domain associated with your access key". A key is not needed for the public RSS feeds: https://www.dvidshub.net/rss/video returned 200 with 20 items, newest 2026-12-11. Each item links to a page such as https://www.dvidshub.net/video/1032885/..., and that page's HTML contains a direct CloudFront MP4 (https://d34w7g4gy10iej.cloudfront.net/video/2612/DOD_112210957/DOD_112210957.mp4). HEAD on that file: HTTP 200, 272 MB, S3-served, no auth. So a no-key path exists: RSS, then page scrape, then file. MP4s are large (hundreds of MB), so the job must use a byte-range or the smaller renditions if offered.
- European Parliament multimedia centre. Direct MP4s are public: the home page HTML lists https://cdn-mmc.watchity.net/.../..._HD.mp4 and ..._FHD.mp4. HEAD: 200, video/mp4, 319 MB, Last-Modified 2026-12-09; a Range request returned 206. Blocker: the site sits behind a bot wall. The home page gave 200 once, video detail pages returned HTTP 202 with an empty body, and /en/search and the API returned 403 to curl. The sitemap index exists (sitemap-en-videos.xml.gz) but its lastmod values are from 2022, so it is not a freshness feed. Treat as reachable only with a browser-like client, and fragile from a datacenter IP.
- European Commission Audiovisual Service. Pages return 200 (video detail 247 KB, sitemap.xml 200) but the page is a JavaScript app; no MP4/m3u8 URL appears in the served HTML. Its backend host api.prd.commavservices.eu answered 404 JSON on the root. Not resolved in this pass; needs a browser or reverse-engineering the app's API.
- White House. whitehouse.gov/videos returns 200 but only links out to YouTube, Rumble and Dropbox; no files of its own. /feed/ and /briefing-room/feed/ are 404. The usable carrier is its YouTube channel (RSS works).
- Senate floor video: senate.gov returned 403 to curl. House: live.house.gov returned 200 but no m3u8/mp4 in the HTML, so it is player-driven. Neither confirmed.
- NASA: images-api.nasa.gov needs no key and works (already in use). Search returned 421 videos for "moon" in 2026 and 699 videos in 2026 overall.
- UK government: gov.uk Atom paths I tried were 404/301; the 10 Downing Street YouTube feed by username returned 0 entries and the "ukgovernment" one returned 1. UK video lives on YouTube/Flickr; no direct file source found. Not ready to wire.
- Companies: RSS/Atom feeds worked without auth for Apple newsroom (200, 20 entries), NVIDIA newsroom, Google blog, Meta (about.fb.com), OpenAI news, Amazon news. Microsoft news and Tesla returned 403 to curl. The feeds give articles; I did not verify which articles carry downloadable MP4s. Their official YouTube channels give RSS but the file itself needs a YouTube download (section 3).

### 2. Keyword/date search

- DVIDS: yes, key-free. https://www.dvidshub.net/rss/search?q=president&type=video returned 430 items, newest first (e.g. "301st Fighter Wing takes Steel Knight 26 by storm", 2026-12-11). The key-based API additionally filters by date; not tested.
- NASA: yes, no key. images-api.nasa.gov/search?media_type=video&q=moon&year_start=2026 returned dated items.
- EP: search exists on the site but returned 403 to curl; not usable unattended without a browser.
- EC: search is in the JS app (also not reachable by plain fetch).
- YouTube channel RSS (https://www.youtube.com/feeds/videos.xml?user=NAME or channel_id=ID): works, no key, returns the 15 latest uploads with dates. It works per channel only; there is no keyword search, so matching on titles has to be done in your own code.
- Company newsroom feeds: per-site feeds, same pattern.

### 3. YouTube as carrier (yt-dlp on GitHub runners)

I could not run yt-dlp (not installed here, and a residential IP would prove nothing about runners). Evidence from sources:

- https://github.com/yt-dlp/yt-dlp/issues/16747 (May 2026): a maintainer states YouTube has blocked by IP "for years", with "Sign in to confirm you are not a bot" as the usual symptom; the same issue shows missing-JS-runtime warnings ("YouTube extraction without a JS runtime has been deprecated").
- https://github.com/yt-dlp/yt-dlp/issues/17395 (Aug 2026): intermittent HTTP 403 on downloads.
- https://github.com/yt-dlp/yt-dlp/issues/18219 (opened 2026-12-09, still open): the bot error, even with cookies.
- Guides found by search (ytdlp.org, DEV Community "yt-dlp Sign in to confirm you're not a bot on a Server: 4 Ways Around It", the AndreRobitaille/TwoRiversReporter issue #87 "datacenter IP") say GitHub Actions and other cloud ranges are flagged; fixes are cookies from a logged-in account, a PO-token provider (bgutil), a current yt-dlp plus a JS runtime (Deno/Node 22+), or a residential proxy. The bgutil README itself says PO tokens no longer bypass the check in most cases. No source I found reports a clean, sustained pass from GitHub-hosted runners.
- Conclusion: expect failures on Ubuntu hosted runners. A macOS hosted runner is still a datacenter IP (GitHub/Azure ranges), so it is not a fix. Reliable options are a self-hosted runner on a home/residential IP, or a paid residential proxy. Cookies from a spare Google account is a credentials item and conflicts with the account/secret rules, so I list it as a rejected route.
- Instagram: unauthenticated profile and reels pages show a login wall (I loaded instagram.com/nowthisnews/reels/ in the browser pane: only a "Sign up / Log in" dialog). Reports from search say datacenter IPs get 403 or login redirects. Not usable unattended.
- X/Twitter: the public syndication endpoint cdn.syndication.twimg.com/tweet-result returned 404 for a guessed ID, which proves nothing either way. I found no 2026 evidence of anonymous X video download working from datacenter IPs. Treat as not usable until tested on a runner.

### 4. Volume and coverage (estimates from feed depth over a few hours or days)

- DVIDS: the RSS showed 20 videos spanning about 5 hours on a Friday, and the video ID reached 1,032,885. Roughly 50 to 100 new videos a day, almost all military unit content (exercises, ceremonies, base life). Covers US defence news only. It will not match politics, markets or tech headlines.
- NASA: about 2 new videos a day (699 in 2026 to date). Space stories only.
- White House YouTube: 15 uploads reached back from 2026-12-11 to 2026-12-07, so about 4 a day. Covers US presidential events, briefings, signings. This is the best single source for "Trump signs..." stories, but only via YouTube.
- EP: the home page offered a handful of fresh MP4s (one dated 2026-12-09, plenary/committee extracts). Perhaps 5 to 20 a day in plenary weeks (my guess). EU politics, but behind a bot wall.
- EC Audiovisual: unmeasured (JS app).
- NVIDIA YouTube: 15 uploads back to 2026-12-07, about 4 a day. Apple: 15 back to 2026-10-27, about 0.3 a day. Microsoft: 15 back to 2026-11-17, about 0.5 a day. SpaceX and OpenAI "user" feeds returned 0 and Tesla 1, so those need a channel_id lookup; not measured.
- Rough coverage of a typical news day: US politics 1 to 3 of 10 stories (White House, Congress if reachable), EU politics 1 to 2, tech companies 2 to 3 (keynotes and product launches only), markets about 0 (no footage source exists in the accepted classes), world events about 1 (DoD, NASA, EP). Realistic total with all accepted sources wired and working: about 25 to 40 percent of stories can get a real clip, more if the YouTube blocker is solved. That share is a judgment call from the feed rates above.

### 5. Class C and how big explainer accounts behave

- Most reachable programmatically: YouTube channels (RSS discovery works with no key; download blocked as above) and a publisher's own site MP4s where they exist (not surveyed). Instagram and X are not reachable unattended.
- I could not observe what @nowthisnews, @businessinsider, @theeconomist, @morningbrew do: Instagram gives anonymous visitors a login wall, and I did not log in or create an account. Searches returned only background (NowThis historically built on text-over-video aggregation; a Business Insider piece from April 2026 warns brands about clipping) with nothing on on-screen credits. So this part is unanswered; it needs someone with a logged-in session to scroll five or six Reels per account and note credit placement.

## Source table

| Source | Access without account Y/N | Search API Y/N | Files per day | Coverage | Blocker |
|---|---|---|---|---|---|
| DVIDS (DoD) via RSS + page scrape | Y (RSS and MP4 open; official API needs a free key) | Y (rss/search?q=, key-free) | ~50-100 | US military only | Large files; page scrape is not a documented API; key signup not tested |
| NASA images-api | Y | Y (q, year, media_type) | ~2 | Space | None (already wired) |
| European Parliament multimedia | Y for files, N for pages (WAF 202/403) | N for curl | ~5-20 (guess) | EU politics, plenary and committees | Bot wall; fragile from datacenter IP |
| EC Audiovisual Service | Partly (pages 200, no file URL seen) | Unknown (JS app) | unmeasured | EU Commission events | JS app; file URL not found by plain fetch |
| White House (via YouTube) | N for files on site; channel RSS Y | Channel RSS only (15 items) | ~4 | US president | YouTube download blocked on runners |
| Senate/House floor | N (403 / player only) | N | unmeasured | Congress | Not reachable by curl |
| UK government (OGL) | Unresolved (YouTube/Flickr only) | N | unmeasured | UK politics | No direct file source found |
| Company YouTube channels (NVIDIA, Apple, Microsoft, etc.) | RSS Y, file N on runner | Per-channel RSS only | NVIDIA ~4, Microsoft ~0.5, Apple ~0.3 | Tech launches | YouTube download blocked on runners |
| Company newsroom sites (Apple, NVIDIA, Google, Meta, OpenAI, Amazon) | Y feeds; MP4 presence unverified | Feed only | low | Tech | Microsoft and Tesla 403; MP4 availability not surveyed |
| Class C: publisher YouTube clips | RSS Y, file N on runner | No | n/a | Broad | Same YouTube blocker; excerpt policy is yours |
| Instagram / X as carriers | N | N | n/a | n/a | Login wall / datacenter blocks |

## Ranked recommendation: wire first

1. DVIDS RSS search (key-free) plus page-scrape MP4. Only source that gives recent, keyword-searchable, directly downloadable government video from an unattended job. Limited to defence stories; add a relevance threshold so it is not forced onto unrelated headlines.
2. NASA images-api. Already wired; keep, and raise its match priority for space headlines.
3. European Parliament MP4s. Files are open and recent, but the site needs a browser-like client; test one scheduled fetch from a GitHub runner before committing (use a headless browser step, not curl).
4. A residential-IP path for YouTube (self-hosted runner on a home machine, or a paid residential proxy), then White House and company channels via RSS discovery plus yt-dlp. This one decision opens up the biggest share of footage (White House, NVIDIA, Apple, Microsoft, class C). Hosted runners alone will most likely fail; verify with a two-day test before building on it.
5. EC Audiovisual Service. Reverse-engineer the JS app's API (api.prd.commavservices.eu) once in a browser; if a stable JSON endpoint appears, it is a legitimate EU source.
6. Company newsroom MP4s (Apple, NVIDIA, Google, Meta). Survey which articles actually carry downloadable MP4s; if they do, this avoids YouTube altogether.

Defer: Instagram, X, Senate/House floor, UK government until a concrete file URL is found.

## Open items to measure next

- Run yt-dlp --simulate (no download) from a GitHub Actions ubuntu and macos runner on a White House video URL, three days in a row. That settles section 3 with data instead of reports.
- Sign up for a DVIDS key only if you want date filters; ask the owner first, since it creates an account.
- Have a person with a logged-in Instagram scroll the named news accounts and record credit practice for class C.
