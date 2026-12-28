"""The pages built on top of the article pages: the 60-second brief, the quiz, company pages, feeds per topic and per
company, and how the desk works with live counts. site.build() calls build() once the articles are written.

The quiz questions come from desk.pick_*, the same selection the Instagram quiz articles use, so a question that cannot
be asked honestly (too few companies, no money figures to compare) is simply not on the page."""
import json
import re
import shutil
from datetime import datetime, time, timedelta, timezone
from email.utils import format_datetime

from . import desk, entities, markets, outlets, photometa, play, redline
from . import site as S
from . import views as V

BRIEF_N = 8
E = S.E


def brief_rows(shown, day):
    """The brief of a day: that day's top articles by news value, the order of the front page (the desk's own score put four politics
    items in a row above the page's lead). Only that day's: the 24 hours before its last article put seven of 26 November's
    articles under a brief dated 27 November."""
    return V.front_rank([p for p in shown if S.day_of(p["published"]) == day])[:BRIEF_N]


def brief_day(shown, days):
    """The day /brief/ shows: the newest with a full brief, so the page is not two articles long just after midnight
    UTC. The newest day when none has BRIEF_N yet."""
    return next((d for d in days if len(brief_rows(shown, d)) >= BRIEF_N), days[0])


def brief_words(rows):
    """Words in the brief and the seconds it takes to read them at a scanning pace (about 205 words a minute)."""
    words = sum(len((p["headlines"][0] + " " + p.get("dek", "")).split()) for p in rows)
    return words, round(words / 3.4)


def puzzle_module(today=None):
    """"Today's puzzle", the first block of the day's brief (E119): one of the games, another each day, with its teaser
    picture (the blank state play.teaser() draws at build). The same block is what a brief by e-mail opens with.
    Empty while Play is not shipped."""
    games = play.live() if "play" in S.SHIPPED else []
    if not games:
        return ""
    today = today or datetime.now(timezone.utc).date()
    slug, title, line, _ = games[today.toordinal() % len(games)]
    href = f"{S.BASE}/play/{slug}/"
    return (f'<aside class="bpuzzle" aria-label="Today\'s puzzle"><div><div class="cap dm">Today\'s puzzle</div>'
            f'<h2><a class="hl" href="{href}">{E(title)}</a></h2><p>{E(line)}</p><a class="more" href="{href}">Play it</a></div>'
            + (f'<a class="tz" href="{href}" tabindex="-1" aria-hidden="true"><img src="{S.BASE}/play/{slug}/assets/teaser.jpg?d={today.isoformat()}" '
               f'alt="" width="1200" height="1200" loading="lazy" decoding="async"></a>' if play.can_draw() else "")
            + '</aside>')


def brief_page(shown, day, m=None, puzzle=False):
    """The brief of a day: a finite column of the top articles, one block each, ending with the closing mark."""
    rows = brief_rows(shown, day)
    words, sec = brief_words(rows)
    items = "".join(f'<article class="bn"><b>{k}</b><div><div class="cap dm">{E(S.topic(p))}</div><h2><a class="hl" href="{S.href(p)}">{E(p["headlines"][0])}</a></h2>'
                    f'<p>{E(p.get("dek", ""))}</p><div class="mt">{S.stamp(p["published"])} &middot; {V.nroom(p)}</div></div></article>'
                    for k, p in enumerate(rows, 1))
    more = len([p for p in shown if S.day_of(p["published"]) == day]) - len(rows)
    stop = (f'<div class="stop"><b>&ndash; 30 &ndash;</b><p>That’s the brief.{f" {more} more from today on the Board." if more > 0 else ""}</p>'
            f'<a class="btn" href="{S.BASE}/board/">The Board</a> {f'<a class="btn alt" href="{S.BASE}/play/">Play today\'s games</a>' if "play" in S.SHIPPED else ""}</div>')
    head = V.head(S.day_label(day), "In brief", "The day’s top stories.")
    # E108: the way to get it every day (the email sign-up waits for a provider; until then the channels that send it)
    head = head.removesuffix("</div>") + (f'<p class="bfollow">Every day at <a href="{S.BASE}/brief/{day}/">its own address</a>; all of them in '
             f'<a href="{S.BASE}/brief/archive/">the brief archive</a>. Get the evening top stories: <a href="{S.BASE}/follow/">follow BoardRead</a>.</p></div>')  # inside the head: alone it took one column of the grid
    return f'<div class="bf">{head}<div class="bcol">{puzzle_module() if puzzle else ""}{items}{stop}</div><div class="bside">{markets.rates_box(m, S.BASE) if m else ""}</div></div>'


def brief_teaser(shown, day):
    """A brief in one line for the archive: its first three sections, then its lead headline."""
    rows = brief_rows(shown, day)
    topics = list(dict.fromkeys(S.topic(p) for p in rows))[:3]
    return ", ".join(topics), (rows[0]["headlines"][0] if rows else "")


def brief_archive(shown, days):
    """/brief/archive/ (E108): every dated brief, newest first, with its three sections and its lead."""
    items = "".join(f'<li><a href="{S.BASE}/brief/{d}/"><b>{E(S.day_label(d))}</b><span class="kick">{E(brief_teaser(shown, d)[0])}</span>'
                    f'<span>{E(brief_teaser(shown, d)[1])}</span></a></li>' for d in days)
    return S.pagehead("The brief archive", "Every day's brief at its own address, newest first.") + f'<div class="prose"><ul class="brief-list">{items}</ul></div>'


def quiz_questions(shown):
    """Up to four questions for the day of the newest article; a type with no data is skipped."""
    if not shown:
        return []
    top, day = S.dt(shown[0]["published"]), S.day_of(shown[0]["published"])
    recent = [p for p in shown if top - S.dt(p["published"]) <= timedelta(hours=48)]
    week = [p for p in shown if top - S.dt(p["published"]) <= timedelta(days=7)]
    qs = [desk.pick_company(day, recent, week), desk.pick_fill(day, recent), desk.pick_bigger(day, week),
          desk.pick_whois(day, week, recent, has_photo=lambda p: p.get("_hires"))]
    return [q for q in qs if q]


WEEK_QUIZ_N = 10    # questions in the week quiz
WEEK_QUIZ_MIN = 5   # fewer than this pass the gate: no week quiz rather than a thin one


def week_end(now):
    """The Friday the week quiz belongs to: the latest Friday noon UTC that has passed. The quiz covers the seven days
    before it, so it comes out every Friday at noon and stays until the next one."""
    day = now.date()
    back = (day.weekday() - 4) % 7
    end = datetime.combine(day - timedelta(days=back), time(12), tzinfo=timezone.utc)
    return end if end <= now else end - timedelta(days=7)


def gate(q):
    """The fact check a question passes before it is asked. Every question must be answerable from a published article
    that still stands as published: None when it passes, else the reason it was dropped."""
    posts, options = q.get("posts") or [], [str(o) for o in q.get("options") or []]
    if not posts or any(S.CORRECTIONS.get(p["id"]) for p in posts):
        return "an article of it was corrected or withdrawn"
    if any(not outlets.source_mix(p) for p in posts):
        return "an article of it names no source"
    if not 2 <= len(options) <= 4 or len({o.strip().lower() for o in options}) != len(options) or not 0 <= q.get("answer", -1) < len(options):
        return "its options are not distinct"
    right, head = options[q["answer"]], posts[0]["headlines"][0]
    if q["type"] == "fill":
        blank = q["question"].replace(",", "")
        if right not in head or "___" not in q["question"] or re.sub(r"[^\d.]", "", right) in blank:
            return "the figure is not the headline's own, or the blank still shows it"
    elif q["type"] == "company":
        text = " ".join([head, posts[0].get("dek") if isinstance(posts[0].get("dek"), str) else "", posts[0].get("body") or ""]).lower()
        if right not in head or right in q["question"] or any(o.lower() in text for o in options if o != right):
            return "a second option fits the article"
    elif q["type"] == "bigger":
        (_, mf), (_, ms) = q["first"], q["second"]
        if mf[1] != ms[1] or mf[2] != ms[2] or mf[3] == ms[3] or (mf[3] > ms[3]) != (q["answer"] == 0):
            return "the two figures do not compare"
    elif q["type"] == "whois":
        if not posts[0].get("person") or right != posts[0]["person"]:
            return "the portrait is not named by its article"
    return None


def week_quiz_questions(shown, now=None):
    """(questions, the Friday): up to WEEK_QUIZ_N questions from the week's published articles, no article asked twice,
    each through gate(). The same pickers as the daily quiz, run article by article down the week's ranking."""
    now = now or datetime.now(timezone.utc)
    end = week_end(now)
    week = [p for p in shown if end - timedelta(days=7) <= S.dt(p["published"]) < end]
    day, used, qs = end.date().isoformat(), set(), []

    def take(q, most, kind):
        if q and sum(x["type"] == kind for x in qs) < most and not any(p["id"] in used for p in q["posts"]) and gate(q) is None:
            qs.append(q)
            used.update(p["id"] for p in q["posts"])
    rest = lambda: [p for p in week if p["id"] not in used]
    for _ in range(2):
        take(desk.pick_bigger(day, rest()), 2, "bigger")
    take(desk.pick_whois(day, week, rest(), has_photo=lambda p: p.get("_hires")), 1, "whois")
    ranked = sorted(week, key=lambda p: -desk._score(p))
    for most_company, most_fill in ((4, 4), (WEEK_QUIZ_N, WEEK_QUIZ_N)):          # a mix first, then whatever fills the ten
        for p in ranked:
            if len(qs) >= WEEK_QUIZ_N:
                break
            if p["id"] in used:
                continue
            take(desk.pick_company(day, [p], week), most_company, "company")
            if p["id"] not in used:
                take(desk.pick_fill(day, [p]), most_fill, "fill")
    qs = qs[:WEEK_QUIZ_N]
    return (desk._order(day, qs, key=lambda q: q["posts"][0]["id"]) if len(qs) >= WEEK_QUIZ_MIN else []), end


def _share(label, path):
    """The score line and its share button; site.js fills the score and shows the button when every question is answered."""
    return (f'<p class="tally" aria-live="polite"></p><p class="qshare" hidden><button type="button" class="btn" data-quiz-share '
            f'data-label="{E(label)}" data-url="{S.SITE}{path}?utm_source=share">Share your score</button></p>')


def week_quiz_page(shown, now=None):
    qs, end = week_quiz_questions(shown, now)
    first = end - timedelta(days=7)
    span = f"{first.day} {first:%b} to {end.day} {end:%b %Y}"
    if not qs:
        return (S.pagehead("Week quiz", f"{span}.") + f'<div class="empty">No week quiz for this week: too few questions passed the fact check. '
                f'<a href="{S.BASE}/quiz/">Today\'s quiz</a></div>')
    return (S.pagehead("Week quiz", f"{span}. {len(qs)} questions from the week's articles, out every Friday at noon UTC.")
            + f'<div class="quiz" data-quiz>{"".join(_question(i, q) for i, q in enumerate(qs, 1))}'
            + _share(f"BoardRead week quiz {end.day} {end:%b}", "/quiz/week/")
            + f'<p class="meta"><a href="{S.BASE}/quiz/">Today\'s quiz</a> · <a href="{S.BASE}/play/">Today\'s puzzles</a></p></div>')


def _question(i, q):
    posts = q["posts"]
    if q["type"] == "bigger":
        prompt = f'Which is bigger: the {E(q["kind"])} of {E(q["first"][1][0])} or of {E(q["second"][1][0])}?'
    elif q["type"] == "whois":
        prompt = "Who is this?"
    else:
        prompt = E(q["question"])
    photo = (f'<figure class="qpic"><span class="pic sq" style="aspect-ratio:4/3">{S.photo_img(posts[0], False, "4/3", box=False)}</span>'
             f'<figcaption class="meta">{E(entities.clean_credit(q.get("credit") or posts[0].get("credit", "")))}</figcaption></figure>') if q["type"] == "whois" else ""
    opts = "".join(f'<li><button type="button" class="opt">{E(o)}</button></li>' for o in q["options"])
    ans = q["options"][q["answer"]]
    if q["type"] == "bigger":
        ans = f'{ans}: ' + "; ".join(f'{E(p["figure"].strip())} for {E(m[0])}' for p, m in (q["first"], q["second"]))
    else:
        ans = E(ans)
    links = "".join(f'<li><a href="{S.href(p)}"><b>{E(p["headlines"][0])}</b></a><span class="meta">'
                    + "".join(f'<a href="{E(u)}" rel="nofollow noopener" target="_blank">{E(o)}</a>' for o, u in outlets.source_mix(p)[:4])
                    + "</span></li>" for p in posts)
    return (f'<section class="q" data-answer="{q["answer"]}" aria-labelledby="q{i}"><h2 id="q{i}" class="lab">{i}. {E(q["title"])}</h2>'
            f'{photo}<p class="prompt">{prompt}</p><ol class="opts">{opts}</ol>'
            f'<details class="ans"><summary>Show the answer</summary><p class="right">{ans}</p>'
            f'<p class="meta">The story and who reported it:</p><ul class="from">{links}</ul></details></section>')


def quiz_page(shown):
    qs = quiz_questions(shown)
    if not qs:
        return S.pagehead("Quiz", "Today's questions.") + '<div class="empty">No quiz yet.</div>'
    iso = S.day_of(shown[0]["published"])
    day, short = S.day_label(iso), f"{int(iso[8:])} {datetime.strptime(iso, '%Y-%m-%d'):%b}"
    return (S.pagehead("Today's quiz", f"{day}. Every question comes from a story on the site.")
            + f'<div class="quiz" data-quiz>{"".join(_question(i, q) for i, q in enumerate(qs, 1))}'
            + _share(f"BoardRead quiz {short}", "/quiz/")
            + f'<p class="meta"><a href="{S.BASE}/quiz/week/">The week quiz</a> · <a href="{S.BASE}/play/">Today\'s puzzles</a></p></div>')


def how_page(shown, everything=None):
    """everything: every article on the site, Sport included. An "article on the site" means one of those, on this page and in the archive;
    Latest, the brief and the main feed carry the business ones, and say so."""
    everything = shown if everything is None else everything
    sport = [p for p in everything if S.is_sport(p)]
    c = S.desk_counts(everything)
    share = round(100 * c["three_plus"] / c["stories"]) if c["stories"] else 0
    return S.pagehead("How it works", "From feed to article.") + f"""<div class="prose">
<h2>Live numbers</h2>
<dl>
<dt>Feeds scanned</dt><dd>{c['feeds']} feeds, fetched every 30 minutes</dd>
<dt>Newsrooms on the site</dt><dd>{c['newsrooms']} newsrooms across {c['stories']} articles{f", {len(sport)} of them Sport" if sport else ""}</dd>
<dt>Articles with three or more newsrooms</dt><dd>{c['three_plus']} of {c['stories']} ({share}%)</dd>
<dt>Companies with a page</dt><dd>{len(S.companies(shown))}, each with at least two articles</dd>
<dt>Articles with a credited photo</dt><dd>{c['photos']}</dd>
</dl>
<h2>From feed to page</h2>
<ol class="steps">
<li><div><b>Scan.</b> The desk fetches newsroom and research-lab feeds and groups coverage of one event into one article.</div></li>
<li><div><b>Score.</b> An article is scored on how many newsrooms carry it and how recent it is. Only articles above a fixed bar go on.</div></li>
<li><div><b>Write.</b> An AI model writes a short report from the source text. It has no other input and no tools.</div></li>
<li><div><b>Check.</b> Code compares the text with the source before anything is public.</div></li>
</ol>
<h2>Checks every published article passes</h2>
<ul>
<li>Every number in the text appears in the source text.</li>
<li>Each sentence is compared with the source text. A sentence whose words are mostly missing from it is rejected.</li>
<li>A photo needs a licence that allows reuse and a credit line, which is shown under it.</li>
<li>A fixed audit of topic, photo, hashtags and stock phrases.</li>
</ul>
<h2>What the coverage bar means</h2>
<p>The bar counts the newsrooms an article draws on. Aggregators and social accounts do not count. A longer bar means more newsrooms reported it. It does not show the article is right.</p>
<p>See also the <a href="{S.BASE}/standards/">standards and corrections policy</a> and the <a href="{S.BASE}/about/">about page</a>.</p>
</div>"""


def company_logo(out, slug, posts, name=""):
    """Copy the company's own sourced logo to img/co-<slug>.<ext>; its site path, or ''.

    Only an article whose first logo is this company's and has a stored source counts: a stored logo.* is the card's
    first logo, which may belong to another company the headline names (/c/nvidia/ showed Gigabyte's mark). No logo
    when the newest article is a critical story (job cuts, bankruptcy, lawsuit), as on the cards."""
    if posts and photometa.critical(posts[0].get("headlines", [""])[0]):
        return ""
    key = name.strip().lower()
    for p in posts:
        first = next((n for n in p.get("logo_names") or [] if n), "")
        sourced = {(m.get("name") or "").strip().lower() for m in p.get("logo_meta") or [] if isinstance(m, dict)}
        if key and (first.strip().lower() != key or key not in sourced):
            continue
        for name in ("logo.svg", "logo.png", "logo.jpg"):
            f = desk.MEDIA / p["id"] / name
            if f.exists():
                dest = f"co-{slug}{f.suffix}"
                shutil.copy(f, out / "img" / dest)
                return f"{S.BASE}/img/{dest}"
    return ""


def company_page(name, slug, rows, logo, base="c", credit=""):
    items = "".join(f'<li><time datetime="{S.iso(p["published"])}">{S.day_label(S.day_of(p["published"]))}</time>'
                    f'<a href="{S.href(p)}"><span class="h-m">{E(p["headlines"][0])}</span><span class="dek">{E(p.get("dek", ""))}</span>'
                    f'{S.meta(E(S.topic(p)), S.cover(p))}</a></li>' for p in rows)
    head = S.pagehead(name, f"{len(rows)} {'article' if len(rows) == 1 else 'articles'} since {S.day_label(S.day_of(rows[-1]['published']))}, newest first.")
    tks = {(t["exchange"], t["symbol"]) for t in (S.ticker_of(p) for p in rows) if t} if base == "c" else set()  # a person has no ticker
    if len(tks) == 1:  # a company whose articles disagree shows no ticker
        head = head.replace("</h1>", f'</h1><p class="meta">{S.ticker_html(next(t for t in (S.ticker_of(p) for p in rows) if t))}</p>', 1)
    if logo:
        head = head.replace('<div class="pagehead">', f'<div class="pagehead"><img class="cologo" src="{logo}" alt="" height="56">', 1)
    return (head + f'<div class="prose wide"><ol class="timeline">{items}</ol>'
            f'<p class="meta"><a href="{S.BASE}/{base}/{slug}/feed.xml">Follow {E(name)} by RSS</a></p>{credit}</div>')


def hub_desc(name, rows):
    """A company or person page's description: what it holds, counted, and the newest headline, so each page's snippet differs."""
    n = f"{len(rows)} {'article' if len(rows) == 1 else 'articles'}"
    return S.clip(f"{name} news from BoardRead: {n} since {S.day_label(S.day_of(rows[-1]['published']))}, each with its sources. "
                  f"Latest: {rows[0]['headlines'][0]}", 200)


HUB_INDEX = {"c": ("Companies", "Every company and institution with at least {n} BoardRead articles, most covered first."),
             "p": ("People", "Every person named in at least {n} BoardRead articles, most covered first.")}


def hub_index(out, base, group, sm):
    """/c/ and /p/: one link to each company or person page that is indexed, most articles first. Without it the address under
    every hub answered 404 and a hub was reached only from an article that named it."""
    title, desc = HUB_INDEX[base]
    desc = desc.format(n=S.MIN_HUB)
    hubs = sorted(((name, slug, rows) for slug, (name, rows) in group.items() if len(rows) >= S.MIN_HUB), key=lambda h: (-len(h[2]), h[0]))
    items = "".join(f'<li><a href="{S.BASE}/{base}/{slug}/">{E(name)}</a> <span class="meta">{len(rows)} articles</span></li>'
                    for name, slug, rows in hubs)
    body = S.pagehead(title, desc) + (f'<div class="prose"><ul class="past">{items}</ul></div>' if hubs
                                      else '<div class="empty">None yet.</div>')
    path = f"/{base}/"
    S.put(out, path, S.page(f"{title} · BoardRead", body, desc, path, noindex=len(hubs) < S.MIN_HUB,
                            ld=S.collection_ld(title, desc, path) if hubs else None))
    if len(hubs) >= S.MIN_HUB:
        sm.append((S.SITE + path, max(S.iso(rows[0]["published"]) for _, _, rows in hubs)))


def feed_for(out, shown_rows, path, title, link):
    items = [(p["headlines"][0], f"{S.SITE}/s/{p['id']}/", format_datetime(S.dt(p["published"])), p.get("dek", ""),
              {"category": S.topic(p), "image": f"{S.BASE}/og/{p['id']}.jpg" if p.get("_og") else None,
               "image_bytes": (out / "og" / f"{p['id']}.jpg").stat().st_size if p.get("_og") else 0}) for p in shown_rows[:50]]
    d = out / path.strip("/")
    d.mkdir(parents=True, exist_ok=True)
    (d / "feed.xml").write_text(S.rss(title, link, items, self_path=f"{path}feed.xml"))


def build_views(out, shown, sm, m, days):
    """The Board, the Feed, the weekly cover, the numbers and Yesterday's paper with its dated editions."""
    if not shown:
        # a site with no articles yet (a new brand's first build) still has the menu: each of its pages exists, empty, instead of a 404
        for path, title, active in (("/board/", "The Board", "board"), ("/feed/", "The Feed", "feed"), ("/numbers/", "The numbers", "numbers"),
                                    ("/paper/", "Yesterday's paper", "paper")):
            if active in S.SHIPPED:
                S.put(out, path, S.page(f"{title} · BoardRead", S.pagehead(title) + '<div class="empty">No articles yet.</div>', "", path,
                                        active=active, noindex=True))
        return
    latest = S.iso(shown[0]["published"])
    pages = (("/board/", "The Board · BoardRead", lambda: V.board(shown, m), "The news as a departures board: newest first, who reported it, the names in the news.", "board"),
             ("/feed/", "The Feed · BoardRead", lambda: V.feed(shown), "The news as cards, biggest first.", "feed"),
             ("/cover/", "The weekly cover · BoardRead", lambda: V.cover_page(shown), "The week’s top stories on one card.", "feed"),
             ("/numbers/", "The numbers · BoardRead", lambda: V.numbers_page(shown, m), "The figures in the news and the official rate series behind them.", "numbers"))
    for path, title, body, desc, active in pages:
        if active not in S.SHIPPED:  # a page is built only once it has shipped, so no menu or link points at a missing page
            continue
        S.put(out, path, S.page(title, body(), desc, path, active=active, body_class="v-" + active,
                                ld=S.collection_ld(title.replace(" · BoardRead", ""), desc, path) if path == "/numbers/" else None))
        sm.append((S.SITE + path, latest))
    if "paper" not in S.SHIPPED:
        return
    ed = V.edition_day(shown)
    eds = sorted({S.day_of(p["published"]) for p in shown}, reverse=True)
    # /paper/ is the dated edition it shows under another name: it carries its own title and says so with a canonical, and is left out
    # of the sitemap, so a search engine sees one copy of the page and not two that change places every midnight
    for path, day, main in [("/paper/", ed, True)] + [(f"/paper/{d}/", d, False) for d in eds]:
        label = S.day_label(day)
        title = "Yesterday's paper" if main and day < S.today() else f"The paper, {label}{', so far' if day >= S.today() else ''}"
        desc = (f"Yesterday’s news as a paper: the edition of {label}." if main
                else f"The paper of {label}{', so far' if day >= S.today() else ''}.")
        S.put(out, path, S.page(f"{title} · BoardRead", V.paper_page(shown, m, day, eds, main), desc, path, active="paper",
                                styles=("views", "paper"), scripts=("paper",), body_class="v-paper",
                                canonical=f"/paper/{day}/" if main else None))
        if not main:
            sm.append((S.SITE + path, latest))


def moved(out, old, new):
    """A page at an old address that sends the reader on: a refresh, a canonical link and a link, out of the index. GitHub
    Pages cannot answer with a 301, so this is the redirect it can serve."""
    url = S.SITE + new
    d = out / old.strip("/")
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Moved</title><meta name="robots" content="noindex">'
        f'<link rel="canonical" href="{E(url)}"><meta http-equiv="refresh" content="0; url={E(S.BASE + new)}"></head>'
        f'<body><p>This page moved to <a href="{E(S.BASE + new)}">{E(url)}</a>.</p></body></html>')


def build(out, shown, sm, cos, everything=None, ppl=None):
    """Pages: /brief/ and its dated archive, /quiz/, /how-it-works/, /c/<slug>/ and the per-topic and per-company feeds."""
    latest = S.iso(shown[0]["published"]) if shown else None
    m = S.MARKETS
    days = list(dict.fromkeys(S.day_of(p["published"]) for p in shown))
    if shown:
        earlier = ('<div class="prose past-wrap"><h2>Earlier briefs</h2><ul class="past">'
                   + "".join(f'<li><a href="{S.BASE}/brief/{d}/">{S.day_label(d)}</a></li>' for d in days[1:30]) + f'</ul><p><a href="{S.BASE}/brief/archive/">The brief archive</a></p></div>') if days[1:] else ""
        S.put(out, "/brief/", S.page("The brief · BoardRead", brief_page(shown, brief_day(shown, days), m, puzzle=True) + earlier,
              "The day’s top stories, one block each.", "/brief/", active="brief"))
        S.put(out, "/brief/archive/", S.page("The brief archive · BoardRead", brief_archive(shown, days),
              "Every day's BoardRead brief at its own address, newest first.", "/brief/archive/", active="brief",
              ld=S.collection_ld("The brief archive", "Every day's BoardRead brief, newest first.", "/brief/archive/")))
        sm.append((f"{S.SITE}/brief/archive/", latest))
        for d in days:
            desc = f"The top articles of {S.day_label(d)}, one block each."
            S.put(out, f"/brief/{d}/", S.page(f"The brief, {S.day_label(d)} · BoardRead", brief_page(shown, d, m), desc,
                                              f"/brief/{d}/", active="brief",
                                              ld=S.collection_ld(f"The brief, {S.day_label(d)}", desc, f"/brief/{d}/", brief_rows(shown, d))))
            sm.append((f"{S.SITE}/brief/{d}/", S.iso(brief_rows(shown, d)[0]["published"])))
    else:
        S.put(out, "/brief/", S.page("The brief · BoardRead", S.pagehead("The brief") + '<div class="empty">No brief yet.</div>',
                                     "The day’s top stories.", "/brief/", active="brief"))
    build_views(out, shown, sm, m, days)
    if "play" in S.SHIPPED:
        play.build(out, shown, sm, pages=everything)
    if desk.growth("revisions"):  # /revisions/ and one page per series (aidaily/revisions.py); the page is an extra, never a failed build
        try:
            from . import revisions
            revisions.build(out, sm)
        except Exception as e:  # noqa: BLE001
            print(f"revisions pages failed: {e}")
    if desk.growth("redline"):  # Filing Redline pages from state/redline/*.json; off until switched on in desk.json
        redline.build_site(out, sm)
    # the questions of the day keep their address beside the games, so no old link breaks
    S.put(out, "/quiz/", S.page("Today's quiz · BoardRead", quiz_page(shown), "Questions built from today's articles, each answer linked to its sources.", "/quiz/", active="quiz"))
    sm.append((S.SITE + "/quiz/", latest))
    S.put(out, "/quiz/week/", S.page("Week quiz · BoardRead", week_quiz_page(shown), "Ten questions from the week's articles, each answer linked to its sources.",
                                     "/quiz/week/", active="quiz"))
    sm.append((S.SITE + "/quiz/week/", latest))
    S.put(out, "/how-it-works/", S.page("How it works · BoardRead", how_page(shown, everything), "How the desk turns feeds into articles, with live counts.", "/how-it-works/"))
    for path in ("/brief/", "/how-it-works/"):
        sm.append((S.SITE + path, latest))
    (out / "img").mkdir(exist_ok=True)
    # an address made before names were transliterated (/p/pedro-s-nchez/) points to the new one, for links already out
    for base, group in (("c", cos), ("p", ppl or {})):
        for slug, (name, _) in group.items():
            old = S.old_slug(name)
            if old and old != slug:
                moved(out, f"/{base}/{old}/", f"/{base}/{slug}/")
    # A company or person page is titled "<name> news", the words people search with, and carries its list as a CollectionPage
    # with an ItemList, as the topic and brief pages do. E039: a page per person in two or more articles; both kinds stay out of
    # the index until they hold MIN_HUB articles.
    from . import pagecards
    for base, group, logo_of in (("c", cos, lambda slug, rows, name: company_logo(out, slug, rows, name)),
                                 ("p", ppl or {}, lambda *_: "")):
        for slug, (name, rows) in group.items():
            path = f"/{base}/{slug}/"
            desc = hub_desc(name, rows)
            logo = logo_of(slug, rows, name)
            credit = pagecards.entity(out, base, slug, name, rows, logo) or ""
            S.put(out, path, S.page(f"{name} news · BoardRead", company_page(name, slug, rows, logo, base=base, credit=credit),
                                    desc, path, feed=(f"boardread. {name}", f"{path}feed.xml"), noindex=len(rows) < S.MIN_HUB,
                                    ld=S.collection_ld(f"{name} news", desc, path, rows[:S.PER])))
            feed_for(out, rows, path, f"boardread. {name}", f"{S.SITE}{path}")
            if len(rows) >= S.MIN_HUB:
                sm.append((f"{S.SITE}{path}", S.iso(rows[0]["published"])))
        hub_index(out, base, group, sm)
    for t in S.NEWS_ORDER:  # Sport is built by site.build, which has its articles
        rows = [p for p in shown if S.topic(p) == t]
        feed_for(out, rows, S.topic_path(t), f"boardread. {t}", f"{S.SITE}{S.topic_path(t)}")
