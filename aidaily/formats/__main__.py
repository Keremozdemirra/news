"""python3 -m aidaily.formats preview OUTDIR   render the example cards (today's data) to OUTDIR
python3 -m aidaily.formats verify          re-read every lesson's sources and check each statement against their text"""
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

from .. import desk, markets
from . import lesson, numbers, quote, ranking, sourcetext
from . import render as FR

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
QUOTES = ("2026-12-01-1324-2", "2026-12-01-0959-3")
NUMBERS = ("2026-11-30-0402-3", "2026-12-01-0135-1")


def post(i):
    return json.loads((desk.QUEUE / i / "post.json").read_text())


def main(argv):
    today = date(2026, 12, 1) if "--today" not in argv else date.fromisoformat(argv[argv.index("--today") + 1])
    if argv[:1] == ["verify"]:
        bad = 0
        for l in lesson.load():
            try:
                lesson.verify(l, today, lambda u: sourcetext.fetch(u, UA))
                print("ok  ", l["id"])
            except Exception as e:  # noqa: BLE001
                bad += 1
                print("FAIL", l["id"], e)
        return 1 if bad else 0
    out = Path(argv[1])
    label = f"{today.day} {today:%b %Y}"
    jobs = {"ranking-valuations": ranking.build(ranking.valuations(), label),
            "ranking-moves": ranking.build(ranking.moves(markets.load(live=False), today), label)}
    for n, pid in enumerate(QUOTES, 1):
        p = post(pid)
        jobs[f"quote-{n}"] = quote.build(quote.make(p, sourcetext.fetch(p["urls"][0], UA)))
    for n, pid in enumerate(NUMBERS, 1):
        p = post(pid)
        jobs[f"numbers-{n}"] = numbers.build(numbers.make(p, sourcetext.fetch(p["urls"][0], UA)))
    for kind in ("explainer", "guide"):
        for n, l in enumerate([l for l in lesson.load() if l["kind"] == kind], 1):
            jobs[f"{kind}-{n}"] = lesson.build(l, today, lambda u: sourcetext.fetch(u, UA))
    only = argv[2:3] and argv[2] not in ("--today",) and argv[2]
    for name, built in jobs.items():
        if only and not name.startswith(only):
            continue
        files, held = FR.render(built, out / name)
        (out / name / "caption.txt").write_text(built["caption"] + "\n")
        print(name, files, held or "gate ok", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
