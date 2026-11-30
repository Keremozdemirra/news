"""The number check on a frozen corpus from a real daily run (tests/fixtures/numbers.json, scripts/golden_numbers.py).

Every real case (the writer's copy, published posts, the desk's own rewrites) must pass; every edited case must be
caught, naming exactly the changed number; a number written another way must pass.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aidaily import copy as C  # noqa: E402

CORPUS = json.loads((ROOT / "tests" / "fixtures" / "numbers.json").read_text())["cases"]


def flagged(story, copy):
    out = set()
    for p in C.verify(story, copy):
        if "numbers" in p and "[" in p:
            out |= set(json.loads(p[p.index("["):].replace("'", '"')))
    return sorted(out)


class GoldenNumbers(unittest.TestCase):
    def test_the_corpus_is_large_and_mixed(self):
        kinds = {c["kind"] for c in CORPUS}
        self.assertGreaterEqual(len(CORPUS), 100)
        self.assertLessEqual({"copy", "published", "rewritten", "lead", "digit", "tenfold", "scale", "format"}, kinds)
        self.assertEqual(len({c["id"] for c in CORPUS}), len(CORPUS))

    def test_every_case_gets_its_verdict(self):
        wrong = [f"{c['id']} {c['kind']} ({c['from']}): expected {c['expect']}, got {got}"
                 for c in CORPUS if (got := flagged(c["story"], c["copy"])) != c["expect"]]
        self.assertEqual(wrong, [], "\n".join(wrong[:20]))

    def test_a_scale_change_is_caught_and_a_spelling_change_is_not(self):
        story = {"title": "Firm raises $40bn", "summary": "Revenue rose 12% to 3.5 billion."}
        self.assertEqual(flagged(story, {"dek": "The firm raised $40m."}), ["40"])
        self.assertEqual(flagged(story, {"dek": "Revenue rose 12 per cent to $3.5bn."}), [])
        self.assertEqual(flagged(story, {"dek": "Revenue reached 3.5 trillion."}), ["3.5"])
        # a number the source also gives bare cannot be contradicted by its scale
        self.assertEqual(flagged({"title": "40 deals", "summary": "It closed $40bn."}, {"dek": "It closed $40m."}), [])


if __name__ == "__main__":
    unittest.main()
