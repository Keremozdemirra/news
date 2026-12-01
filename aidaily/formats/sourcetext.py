"""Readable text of a fetched article page, for the quote and numbers cards.

Only what the page shows as running text is kept (paragraphs, headings, list items, blockquotes); scripts, styles,
navigation and forms are dropped. A domain with a text-and-data-mining reservation (aidaily/tdm.py) is never read.
"""
import html
import re
import urllib.request
from html.parser import HTMLParser

SKIP = {"script", "style", "nav", "header", "footer", "form", "aside", "noscript", "svg", "figure", "button"}
BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "div", "br", "tr", "section", "article"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        if tag in BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        if tag in BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def page_text(markup):
    """The running text of an HTML page, one paragraph per line."""
    p = _Text()
    p.feed(markup)
    lines = (re.sub(r"[ \t ]+", " ", l).strip() for l in "".join(p.out).splitlines())
    return "\n".join(l for l in lines if l)


def fetch(url, ua, timeout=25):
    """The page's text, or "" when it cannot be read or its domain reserves text-and-data mining."""
    from .. import feeds, tdm
    if tdm.is_reserved(url):
        return ""
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=feeds.CTX) as r:
            raw = r.read(3_000_000)
    except Exception:  # noqa: BLE001  an unreadable page is simply no source
        return ""
    return page_text(raw.decode("utf-8", "replace"))
