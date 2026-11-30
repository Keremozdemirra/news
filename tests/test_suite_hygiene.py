"""The suite itself: a second class of the same name in one module silently replaces the first, and its tests never run
(two did, until 2026-11-30: test_desk.Formats and test_writer_quality.CompanyTag)."""
import ast
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent


class Hygiene(unittest.TestCase):
    def test_no_module_defines_a_name_twice(self):
        for f in sorted(TESTS.glob("test_*.py")):
            names = [n.name for n in ast.parse(f.read_text()).body if isinstance(n, (ast.ClassDef, ast.FunctionDef))]
            self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [], f.name)

    def test_no_test_class_defines_a_method_twice(self):
        for f in sorted(TESTS.glob("test_*.py")):
            for c in ast.walk(ast.parse(f.read_text())):
                if isinstance(c, ast.ClassDef):
                    names = [n.name for n in c.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]
                    self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [], f"{f.name}: {c.name}")


if __name__ == "__main__":
    unittest.main()
