"""Every global name a module reads must exist in it. Two did not (28 Dec 2026): templates._POS, so every photo without a found head
fell back to a fixed crop inside an `except`, and desk in prepare()."""
import builtins
import pathlib
import symtable
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent / "aidaily"


def undefined(source, name):
    top = symtable.symtable(source, name, "exec")
    known = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    known |= set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    read = set()

    def walk(table):
        for s in table.get_symbols():
            if s.is_global() and s.is_referenced():
                read.add((s.get_name(), table.get_name()))
            if s.is_declared_global() and s.is_assigned():
                known.add(s.get_name())
        for child in table.get_children():
            walk(child)
    walk(top)
    return sorted(r for r in read if r[0] not in known)


class Names(unittest.TestCase):
    def test_a_missing_name_is_found(self):
        self.assertEqual(undefined("def f():\n    return _GONE\n", "x"), [("_GONE", "f")])

    def test_every_module(self):
        for path in sorted(ROOT.glob("*.py")):
            with self.subTest(path.name):
                self.assertEqual(undefined(path.read_text(), path.name), [])


if __name__ == "__main__":
    unittest.main()
