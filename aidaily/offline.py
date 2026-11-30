"""The installable app (E052): the web manifest and a small service worker.

The manifest asks for a standalone window and offers a Play shortcut. The worker keeps the site's own styles, scripts,
fonts and icons and the last front page it loaded, so an installed Boardread opens without a network. It caches nothing
else, and it is only registered inside the installed app (site.js checks the display mode): a reader who visits in a
browser tab gets nothing stored on the device, which § 25 TDDDG would otherwise ask consent for.
"""
import json


def manifest(base, tagline):
    return {"id": base + "/", "name": "Boardread", "short_name": "Boardread", "description": tagline,
            "start_url": base + "/", "scope": base + "/", "display": "standalone",
            "background_color": "#ffffff", "theme_color": "#ffffff",
            "icons": [{"src": f"{base}/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": f"{base}/icon-512.png", "sizes": "512x512", "type": "image/png"}],
            "shortcuts": [{"name": "Play", "short_name": "Play", "description": "Today's games", "url": f"{base}/play/",
                           "icons": [{"src": f"{base}/icon-192.png", "sizes": "192x192", "type": "image/png"}]},
                          {"name": "Latest", "short_name": "Latest", "url": f"{base}/latest/",
                           "icons": [{"src": f"{base}/icon-192.png", "sizes": "192x192", "type": "image/png"}]}]}


def shell(base, asset_v, font_v, fonts):
    """The files an installed Boardread needs to draw any page it has: styles, scripts, fonts and icons, at the
    addresses the pages ask for (with their version query)."""
    assets = [f"{base}/assets/{n}?v={asset_v}" for n in ("site-views.css", "site-views-reader.css", "theme.js", "site.js", "reader.js")]  # the bundles pages link (site.css_bundle)
    # the fonts at the address the page's @font-face asks for: the variable serif carries its version, the others none
    return assets + [f"{base}/fonts/{f}" + (f"?v={font_v}" if f.startswith("Newsreader") else "") for f in fonts] + [
        f"{base}/icon-192.png", f"{base}/manifest.webmanifest"]


def worker(base, asset_v, font_v, fonts):
    """sw.js: the shell cache first; a page from the network first, with the copy kept for the front page only, and that
    copy (or the page itself, if the cache holds it) when the network fails. One cache per asset version; older ones go."""
    name = f"boardread-{asset_v}-{font_v}"
    return f"""/* Boardread's service worker, written by the site build (aidaily/offline.py). Registered only in the installed app. */
"use strict";
const CACHE = {json.dumps(name)};
const SHELL = {json.dumps(shell(base, asset_v, font_v, fonts))};
const FRONT = {json.dumps(base + "/")};
self.addEventListener("install", e => {{
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
}});
self.addEventListener("activate", e => {{
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
}});
self.addEventListener("fetch", e => {{
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin) return;
  if (req.mode === "navigate") {{
    e.respondWith(fetch(req).then(res => {{
      if (res.ok && url.pathname === FRONT) {{ const copy = res.clone(); caches.open(CACHE).then(c => c.put(FRONT, copy)); }}
      return res;
    }}).catch(() => caches.match(req).then(hit => hit || caches.match(FRONT))));
    return;
  }}
  if (SHELL.includes(url.pathname + url.search)) e.respondWith(caches.match(req).then(hit => hit || fetch(req)));
}});
"""
