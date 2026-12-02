"""Known vulnerabilities in every pinned dependency, from the OSV database (osv.dev, the source pip-audit reads).

    python3 scripts/audit.py            exit 1 and one line per advisory when a pinned version is affected

The pins: requirements-*.txt (PyPI), tools/*/package-lock.json and any `npm install -g <pkg>@<version>` line in the workflows (npm). Standard
library only, so the weekly audit job installs nothing it would itself have to trust.
"""
import json
import os
import re
import ssl
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OSV = "https://api.osv.dev/v1/querybatch"
# python.org builds ship without a CA bundle; macOS keeps one here (the same rule as aidaily/feeds.py)
CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None)


def pins(root=ROOT):
    """[(ecosystem, name, version)] for every pinned dependency."""
    out = []
    for f in sorted(root.glob("requirements*.txt")):
        for m in re.finditer(r"(?m)^([A-Za-z0-9_.-]+)==([^\s\\;]+)", f.read_text()):
            out.append(("PyPI", m.group(1), m.group(2)))
    for f in sorted((root / ".github" / "workflows").glob("*.yml")):
        for m in re.finditer(r"npm install -g [^\n]*?(@?[a-z0-9][\w./-]*)@(\d[\w.-]*)", f.read_text()):
            out.append(("npm", m.group(1), m.group(2)))
    # the lock, not package.json: it names every package npm ci installs, the platform binaries included
    for lock in sorted((root / "tools").glob("*/package-lock.json")):
        for path, meta in json.loads(lock.read_text()).get("packages", {}).items():
            if path and meta.get("version"):
                out.append(("npm", path.split("node_modules/")[-1], meta["version"]))
    return sorted(set(out))


def query(items, opener=urllib.request.urlopen):
    body = json.dumps({"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in items]}).encode()
    req = urllib.request.Request(OSV, data=body, headers={"Content-Type": "application/json", "User-Agent": "boardread audit"})
    with opener(req, timeout=30, context=CTX) as r:
        return json.loads(r.read())["results"]


def main(opener=urllib.request.urlopen):
    items = pins()
    found = []
    for (eco, name, ver), res in zip(items, query(items, opener)):
        for v in res.get("vulns") or []:
            found.append(f"{eco} {name}=={ver}: {v['id']}")
    print(f"audit: {len(items)} pinned dependencies, {len(found)} known advisories")
    for line in found:
        print(f"::error::{line} (https://osv.dev/vulnerability/{line.rsplit(': ', 1)[1]})")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
