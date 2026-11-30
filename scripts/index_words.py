"""Words on every page a search engine is sent to: the pages listed in sitemap.xml and news-sitemap.xml of a built site,
counted from the page's <main>, plus how many article pages are indexed and how many are noindex.

usage: python3 scripts/index_words.py [SITE_DIR | https://boardread.news] [--min N]
exit 1 when a listed page has fewer than N words (default 60). A URL reads the live site instead of a build.
"""
import html
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import site as S  # noqa: E402

words = S.page_words


def reader(root):
    """path -> page text, from a build directory or the live site."""
    if root.startswith("http"):
        # curl, not urllib: the Mac's Python has no CA bundle of its own
        return lambda path: subprocess.run(["curl", "-sfL", "-A", "boardread-index-check", root.rstrip("/") + path],
                                           capture_output=True, text=True, check=True).stdout
    return lambda path: (Path(root) / path.lstrip("/") / ("" if path.endswith(".xml") else "index.html")).read_text()


def main():
    least = int(sys.argv[sys.argv.index("--min") + 1]) if "--min" in sys.argv else 60
    args = [a for a in sys.argv[1:] if not a.startswith("--") and a != str(least)]
    get = reader(args[0] if args else "_site")
    base = urlsplit(S.SITE).path.rstrip("/")
    listed = {}
    for name in ("/sitemap.xml", "/news-sitemap.xml"):
        for loc in re.findall(r"<loc>([^<]+)</loc>", get(name)):
            path = urlsplit(html.unescape(loc)).path[len(base):] or "/"
            if path not in listed:
                listed[path] = words(get(path))
    arts = [p for p in listed if p.startswith("/s/")]
    noindex = sum(1 for p in arts if S_NOINDEX.search(get(p)))
    thin = sorted((n, p) for p, n in listed.items() if n < least)
    print(f"sitemap pages: {len(listed)}  articles among them: {len(arts)}  of those marked noindex: {noindex}")
    print(f"listed pages under {least} words: {len(thin)}")
    for n, p in thin:
        print(f"  {n:4d}  {p}")
    return 1 if thin else 0


S_NOINDEX = re.compile(r'<meta name="robots" content="[^"]*noindex')

if __name__ == "__main__":
    sys.exit(main())
