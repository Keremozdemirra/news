"""No publisher's text beyond a very short extract in the public repo (Kerem, 2026-11-30, E022). Feed summaries frozen
for tests are cut to EXTRACT words; the whole text stays in ~/agents/projects/loopbrief-desk-fixtures/, never committed."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTRACT = 25
# one exception, named so it stays visible: the number-check corpus (E029) keeps each source's sentences that hold a
# digit, up to 78 words; whether that is short enough is an open question to Kerem (2026-11-30)
ALLOWED = {"tests/fixtures/numbers.json"}


def summaries(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "summary" and isinstance(v, str):
                yield path, v
            else:
                yield from summaries(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from summaries(v, f"{path}[{i}]")


class FixtureText(unittest.TestCase):
    def test_no_summary_under_tests_is_longer_than_an_extract(self):
        long = []
        for f in sorted((ROOT / "tests").rglob("*.json")):
            rel = str(f.relative_to(ROOT))
            if rel in ALLOWED:
                continue
            try:
                data = json.loads(f.read_text())
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("written") is True:  # text written for the test (the known failures), no feed's
                continue
            long += [f"{rel}{p}: {len(t.split())} words" for p, t in summaries(data)
                     if len(t.replace(" […]", "").split()) > EXTRACT]
        self.assertEqual(long, [], "\n".join(long[:20]))

    def test_the_whole_text_folder_and_a_full_copy_are_ignored(self):
        ignore = (ROOT / ".gitignore").read_text()
        self.assertIn("tests/fixtures/full/", ignore)
        self.assertIn("*.full.json", ignore)


if __name__ == "__main__":
    unittest.main()
