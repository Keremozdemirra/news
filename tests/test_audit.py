"""scripts/audit.py: every pin is found and an advisory turns the run red."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import audit  # noqa: E402


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Audit(unittest.TestCase):
    def test_the_pins_are_the_requirements_and_the_npm_cli(self):
        got = audit.pins()
        names = {(e, n) for e, n, _ in got}
        self.assertIn(("PyPI", "Pillow"), names)
        self.assertIn(("PyPI", "playwright"), names)
        self.assertIn(("npm", "@anthropic-ai/claude-code"), names)
        self.assertTrue(all(v[0].isdigit() for _, _, v in got))

    def test_requirements_are_pinned_by_hash(self):
        root = Path(audit.ROOT)
        for f in root.glob("requirements*.txt"):
            reqs = [l for l in f.read_text().splitlines() if l.strip() and not l.startswith("#") and not l.strip().startswith("--hash=")]
            for line in reqs:
                self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[\w.]+ \\$", f"{f.name}: {line}")
            self.assertGreater(f.read_text().count("--hash=sha256:"), len(reqs) - 1, f.name)

    def test_an_advisory_fails_the_run(self):
        def opener(req, timeout=None, context=None):
            n = len(json.loads(req.data)["queries"])
            return Resp(json.dumps({"results": [{"vulns": [{"id": "GHSA-x"}]}] + [{}] * (n - 1)}).encode())
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(audit.main(opener), 1)
        self.assertIn("::error::", out.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(audit.main(lambda req, timeout=None, context=None: Resp(json.dumps({"results": [{}] * 9}).encode())), 0)


class Pin(unittest.TestCase):
    def test_the_block_lists_every_file_hash_once(self):
        import pin
        body = {"urls": [{"digests": {"sha256": "b" * 64}}, {"digests": {"sha256": "a" * 64}}, {"digests": {"sha256": "a" * 64}}]}
        got = pin.block("Pkg", "1.2.3", opener=lambda url, timeout=None, context=None: Resp(json.dumps(body).encode()))
        self.assertEqual(got, f"Pkg==1.2.3 \\\n    --hash=sha256:{'a' * 64} \\\n    --hash=sha256:{'b' * 64}")


if __name__ == "__main__":
    unittest.main()
