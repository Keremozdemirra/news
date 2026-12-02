#!/usr/bin/env python3
"""Regenerates games/<slug>/assets/share.jpg from play.game_share_html, so the committed cards follow the cover system.
  python3 scripts/game_shares.py [out_dir]   (no out_dir: writes the committed files)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import play  # noqa: E402

out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
for slug, *_ in play.GAMES:
    dest = (out / f"{slug}.jpg") if out else play.GAMES_DIR / slug / "assets" / "share.jpg"
    out and out.mkdir(parents=True, exist_ok=True)
    print(slug, "ok" if play.game_share(slug, dest) else "FAILED", dest)
