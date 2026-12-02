"""The "Cite this" block under a ranking or an explainer: the citation as plain text, one line a reader can copy, and the
page's address as a link. The text names the page, the site, the date the data was read and where the figures come from,
so a citing page carries the primary source too. Standard library only."""
from html import escape as E


def text(title, url, read, source):
    """The citation: BoardRead. "Title". Read 1 Dec 2026. Figures from <source>. https://..."""
    return f'BoardRead. "{title}". {read}. Figures: {source}.' + (f" {url}" if url else "")


def block(title, url, read, source):
    """The HTML block. `read` is a readable date such as "Read 1 Dec 2026"; `url` is the page's full address, or "" when
    the build has no site address. The address inside the citation is the link, so it appears once."""
    line = text(title, "", read, source)
    link = f' <a href="{E(url)}">{E(url)}</a>' if url else ""
    return (f'<section class="cite" aria-labelledby="cite-h"><h2 id="cite-h">Cite this</h2>'
            f'<p class="cite-text">{E(line)}{link}</p></section>')
