"""Print a requirements line for one PyPI release with the sha256 of every file PyPI serves for it.

    python3 scripts/pin.py Pillow 13.0.1      paste the output over the old block in requirements-*.txt

Standard library only. pip then installs that version and nothing else (--require-hashes).
"""
import json
import os
import ssl
import sys
import urllib.request

CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None)


def block(name, version, opener=urllib.request.urlopen):
    with opener(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30, context=CTX) as r:
        files = json.loads(r.read())["urls"]
    hashes = sorted({f["digests"]["sha256"] for f in files})
    if not hashes:
        raise SystemExit(f"{name} {version}: PyPI lists no files")
    return f"{name}=={version} \\\n" + " \\\n".join(f"    --hash=sha256:{h}" for h in hashes)


if __name__ == "__main__":
    print(block(sys.argv[1], sys.argv[2]))
