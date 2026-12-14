# SEO baseline, 11 December 2026

Measured 2026-12-11 between 20:40 and 21:30 UTC, before any change from this pass went live. Every number below was read from
the live site or from a search tool on that day. A rank is given only where it was seen.

## What is indexable

From `https://boardread.news/status/status.json` (the site's own `indexing` block):

| | Value |
|---|---|
| Articles on the site | 766 |
| Articles offered to search (index gate passed) | 36 (4.7%) |
| Articles in the last 48 h | 129 |
| Of those, offered to search | 7 (5.4%) |
| Median own words per article, last 48 h | 40 (the gate asks for 60) |
| Blocked by: own words / short / business angle / linked sources / newsrooms | 111 / 60 / 44 / 39 / 31 |
| Offered at a 30-, 40-, 50-, 60-, 80-word bar | 26 / 23 / 12 / 7 / 1 |

`sitemap.xml`: 283 URLs, of them 36 articles, 20 company pages (`/c/`), 14 person pages (`/p/`), 36 topic pages and pages of
them, 46 archive days. `news-sitemap.xml`: 7 articles.

The gate (`site.indexable`: two newsrooms, two linked sites, 60 own words, not marked short, a business angle) is the owner's
policy against Google's scaled-content spam rule. It was not changed in this pass.

## Technical state found

Already in place before this pass: NewsArticle JSON-LD with three 1200 px images (16:9 1200x675, 4:3 1200x900, 1:1 1200x1200),
`datePublished`/`dateModified` with a timezone, publisher NewsMediaOrganization with logo, policies and `sameAs`; BreadcrumbList;
`max-image-preview:large`; canonical and og:url on every page; `robots.txt` naming both sitemaps; news sitemap of the last 48 h;
RSS per site, topic, company and person; IndexNow after each deploy; `llms.txt`; about, standards and corrections, how it
works, contact, Impressum and privacy pages; a Search Console ownership file. Lighthouse on the 11 December 03:00 UTC run:
front page performance 1, an article 0.99, SEO 1 on both.

Gaps found:

- Article `<title>` cut at 70 characters with an ellipsis, dropping the searched words of long headlines.
- `/c/` and `/p/` answered 404; company and person pages were reached only from articles.
- Company and person pages: no structured data, the title was the bare name ("Nvidia · BoardRead"), and the description was
  the same sentence on every page.
- The home page WebSite had no `alternateName`, and "board read" (two words) returned no BoardRead page.
- No Bing Webmaster verification on the site (no `msvalidate.01` meta or `BingSiteAuth.xml`).

## Brand queries

Tools: WebSearch (backend not named), Exa. Jina search had no API key, so it returned nothing. Google and DuckDuckGo
refused automated fetches (a JavaScript interstitial and a bot challenge); they were not retried.

| Query | WebSearch | Exa |
|---|---|---|
| BoardRead | not in results (a Java class BoardReader, Wikipedia "Board") | /standards/ at 5 |
| board read | not in results | /rankings/ at 1 |
| boardread news | not in results (board.com) | /how-it-works/ 1, /about/ 2, /board/ 3, /rankings/ 4 |
| BoardRead news site | not in results (board.com) | not measured (rate limit) |
| boardread.news | not in results (a newsletter "Board News Today") | not measured (rate limit) |

`site:boardread.news`: WebSearch 0 URLs; Bing (curl, HTTP 200) 0 URLs, the page fell back to unrelated results.

Names competing for the brand query: BoardReader (boardreader.com, a forum search engine), Board International (board.com),
Boardable, the newsletter "Board News Today".

What AI answer engines say: no third-party page describes BoardRead. Exa returns only the site's own words ("Business news
written by AI, with every source linked") and its Bluesky profile.

## Story queries

20 queries, each on WebSearch and Exa: boardread.news appeared in none of the 40 runs. Reuters and AP win directly or through
syndication (investing.com, streetinsider), then CNBC, BBC, the Guardian, Variety, Business Insider and the primary source.

| # | Query | BoardRead page | Index gate |
|---|---|---|---|
| 1 | Nvidia compliance roles | /s/2026-11-30-1830-1/ | indexable |
| 2 | Carney foreign intelligence service | /s/2026-12-10-1849-2/ | noindex |
| 3 | Air Force Cloud One breach | /s/2026-11-27-1227-1/ | indexable |
| 4 | Dario Amodei tech CEOs thin skin media | /s/2026-12-11-1656-3/ | indexable |
| 5 | GTA VI eight Game Awards game of the year | /s/2026-12-11-1241-1/ | indexable |
| 6 | Costco CEO tech outages shoppers stores | /s/2026-12-11-0605-1/ | indexable |
| 7 | Jensen Huang apologizes Congress suspected Chinese spy | /s/2026-12-10-1927-1/ | indexable |
| 8 | Woolworths website apps offline | /s/2026-12-10-0245-1/ | indexable |
| 9 | Nvidia cuts Jensen Huang salary $1 | /s/2026-12-09-2252-3/ | indexable |
| 10 | Exa raises $500 million $7 billion valuation | /s/2026-12-09-2252-2/ | indexable |
| 11-20 | Maryland emergency, Deloitte payroll, quantum export curbs, Ryanair breach, Nissan $1.4bn, OpenAI Aolian, Netflix World Cup rights, IEA 2027 oil supply, Treasury £570m Palantir, SNB 0% | on the site | noindex |

Limits: Exa returns 4 to 8 results and WebSearch is US-only, so a BoardRead page below that depth would not be seen. Absence
here does not prove a page is out of Google's index; Search Console's page indexing report is the source for that.

## Reading

The site is technically ready for Google News and Discover. What holds it back is not markup: 95% of its articles are kept out
of search by its own gate, the ones that pass compete with the newsrooms they are written from, and the brand has no
third-party mentions yet. Search Console and Bing Webmaster data, which only the owner can open, are the next measurement.
