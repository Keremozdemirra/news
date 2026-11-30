"""Freeze the number-check golden corpus (tests/fixtures/numbers.json) from one real daily run's output folder.

    python3 scripts/golden_numbers.py out/2026-11-26 [--queue queue]

Real cases, each expected to pass because the desk ran or published it:
  copy        the writer's copy for each chosen story (copy.json against chosen.json)
  published   a published post's headline, dek, figure and report against the story it came from (digest.json)
  rewritten   the corrected dek and report the desk wrote over a published post
  lead        a story's own numeric sentence, as a writer that only restates it would
Edited cases, built from those by one change, with the numbers the check must name:
  digit, tenfold, scale   a number changed, multiplied by ten, or given another scale ("bn" for "m")
  format                  the same number written another way ("bn" for "billion", "%" for "per cent"): must pass

Only the title and the sentences of the summary that hold a digit are kept from each feed item: nothing else of a
third-party text bears on a number check.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aidaily import copy as C  # noqa: E402

FIELDS = ("headline", "dek", "figure", "x_post", "linkedin_post")
SWAP = {"bn": "m", "billion": "million", "m": "bn", "million": "billion", "tn": "bn", "trillion": "billion"}
SAME = [("billion", "bn"), ("million", "m"), ("per cent", "%"), ("percent", "%")]


def slim(story):
    sents = [s for s in re.split(r"(?<=[.!?])\s+", story.get("summary") or "") if re.search(r"\d", s)]
    return {"title": story.get("title", ""), "summary": " ".join(sents)}


def flagged(story, copy):
    """The numbers the check names, read back from verify()'s problem lines."""
    out = set()
    for p in C.verify(story, copy):
        if "numbers" in p and "[" in p:
            out |= set(json.loads(p[p.index("["):].replace("'", '"')))
    return sorted(out)


def edits(case, src_nums, src_scaled):
    """Edited copies of one passing case: (kind, copy, expected numbers)."""
    out = []
    for field in FIELDS:
        text = case["copy"].get(field) or ""
        for m in C.SCALED.finditer(text):
            n, unit = m.group(1), m.group(2) or ""
            if len(n.replace(",", "")) == 4 and n.startswith(("19", "20")):
                continue  # a year: changing it tests the period check, not this one
            last = int(n[-1])
            d = n[:-1] + str((last + 1) % 10)
            if d.replace(",", "") not in src_nums:
                out.append(("digit", {**case["copy"], field: text[:m.start(1)] + d + text[m.end(1):]}, [d.replace(",", "")]))
            t = n.replace(",", "") + "0"
            if "." not in n and t not in src_nums:
                out.append(("tenfold", {**case["copy"], field: text[:m.start(1)] + t + text[m.end(1):]}, [t]))
            # skipped when the source also gives this number at the new scale ("$6M ... 6B tokens"): digits alone
            # cannot tell which figure the copy means
            if unit.lower() in SWAP and C.SCALE[SWAP[unit.lower()]] not in src_scaled.get(n.replace(",", ""), set()):
                new = SWAP[unit.lower()]
                out.append(("scale", {**case["copy"], field: text[:m.start(2)] + new + text[m.end(2):]}, [n.replace(",", "")]))
        for long, short in SAME:
            if re.search(rf"\d\s?{long}\b", text):
                out.append(("format", {**case["copy"], field: re.sub(rf"(\d)\s?{long}\b", rf"\1{short}" if short != "%" else r"\1%", text)}, []))
    return out


def main(run, queue):
    run, queue = Path(run), Path(queue)
    chosen = json.loads((run / "chosen.json").read_text())
    copies = {c["id"]: c for c in json.loads((run / "copy.json").read_text())}
    stories = json.loads((run / "digest.json").read_text())["stories"]
    by_url = {s["url"]: s for s in stories}
    real = []
    for i, s in enumerate(chosen):
        c = copies.get(str(i))
        if c:
            real.append({"kind": "copy", "from": f"{run.name} copy.json #{i}", "story": slim(s),
                         "copy": {f: c.get(f, "") for f in FIELDS if c.get(f)}})
    for f in sorted(queue.glob("*/post.json")):
        p = json.loads(f.read_text())
        url = next((u for u in p.get("urls") or [] if u in by_url), None)
        if not url or p.get("status") not in ("published", "web", "deleted"):
            continue
        cp = {"headline": (p.get("headlines") or [""])[0], "dek": p.get("dek", ""), "figure": p.get("figure", ""),
              "linkedin_post": p.get("body", "")}
        real.append({"kind": "published", "from": f"queue/{p['id']}", "story": slim(by_url[url]), "copy": {k: v for k, v in cp.items() if v}})
        rw = p.get("rewritten")
        if isinstance(rw, dict) and (rw.get("dek") or rw.get("body")):
            real.append({"kind": "rewritten", "from": f"queue/{p['id']} rewritten {rw.get('at', '')[:10]}", "story": slim(by_url[url]),
                         "copy": {k: v for k, v in {**cp, "dek": rw.get("dek") or cp["dek"], "linkedin_post": rw.get("body") or cp["linkedin_post"]}.items() if v}})
    for s in stories:
        st = slim(s)
        first = next((x for x in re.split(r"(?<=[.!?])\s+", st["summary"]) if re.search(r"\d", x)), "")
        if first and len(first) < 300:
            real.append({"kind": "lead", "from": f"{run.name} digest.json {s['url']}", "story": st, "copy": {"linkedin_post": first}})
    cases = []
    for case in real:
        got = flagged(case["story"], case["copy"])
        if got:
            print(f"real case flagged, left out for review: {case['from']}: {got}", file=sys.stderr)
            continue
        cases.append({**case, "expect": []})
        src = C._numbers(C.source_text(case["story"]))
        for kind, cp, want in edits(case, src, C._scaled(C.source_text(case["story"]))):
            cases.append({"kind": kind, "from": case["from"], "story": case["story"], "copy": cp, "expect": want})
    for i, c in enumerate(cases):
        c["id"] = f"n{i + 1:03d}"
    out = {"frozen": run.name, "about": __doc__.split("\n\n")[0], "cases": [{k: c[k] for k in ("id", "kind", "from", "expect", "story", "copy")} for c in cases]}
    (ROOT / "tests" / "fixtures" / "numbers.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    kinds = {}
    for c in cases:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    print(len(cases), kinds)


if __name__ == "__main__":
    args = sys.argv[1:]
    q = args[args.index("--queue") + 1] if "--queue" in args else str(ROOT / "queue")
    main(args[0], q)
