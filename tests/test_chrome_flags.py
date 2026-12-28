"""Every headless Chrome we start gets a mock keychain (a real one puts a dialog on the owner's screen) and no sound."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEED = ("--use-mock-keychain", "--mute-audio")


def bare_launches():
    out = []
    for folder in ("aidaily", "scripts", "tests", ".github"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.suffix not in (".py", ".sh", ".yml", ".js") or path == Path(__file__).resolve():
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "--headless" in line and not all(flag in line for flag in NEED):
                    out.append(f"{path.relative_to(ROOT)}:{n}")
    return out


class ChromeLaunches(unittest.TestCase):
    def test_no_headless_launch_lacks_the_flags(self):
        self.assertEqual(bare_launches(), [])


if __name__ == "__main__":
    unittest.main()
