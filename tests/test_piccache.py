"""The store of drawn pictures: same input, same picture, nothing drawn twice; a changed input or a failure is drawn again."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import piccache


class PicCache(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.photo = self.dir / "photo.jpg"
        self.photo.write_bytes(b"one")
        self.drawn = 0
        env = mock.patch.dict(os.environ, {"DESK_PIC_CACHE": str(self.dir / "store")})
        env.start()
        self.addCleanup(env.stop)
        piccache.sweep()

    def make(self, name="a.jpg", width=480, ok=True):
        dest = self.dir / name

        def draw():
            self.drawn += 1
            if ok:
                dest.write_bytes(b"pic:" + self.photo.read_bytes())
            return ok
        return piccache.make(dest, ("page", self.photo, width), draw), dest

    def test_same_input_is_drawn_once(self):
        self.make()
        ok, dest = self.make("b.jpg")
        self.assertTrue(ok)
        self.assertEqual(self.drawn, 1)
        self.assertEqual(dest.read_bytes(), b"pic:one")

    def test_a_changed_photo_or_size_is_drawn_again(self):
        self.make()
        self.make(width=960)
        self.photo.write_bytes(b"two")
        _, dest = self.make()
        self.assertEqual(self.drawn, 3)
        self.assertEqual(dest.read_bytes(), b"pic:two")

    def test_a_failure_is_not_stored(self):
        self.assertFalse(self.make(ok=False)[0])
        self.assertTrue(self.make()[0])
        self.assertEqual(self.drawn, 2)

    def test_sweep_drops_what_the_build_did_not_use(self):
        self.make()
        self.assertEqual(piccache.sweep(), {"kept": 0, "made": 1})
        self.make(width=960)
        piccache.sweep()
        self.assertEqual(len(list((self.dir / "store").iterdir())), 1)
        self.make()
        self.assertEqual(self.drawn, 3)

    def test_off_without_the_setting(self):
        with mock.patch.dict(os.environ):
            del os.environ["DESK_PIC_CACHE"]
            self.make()
            self.make()
        self.assertEqual(self.drawn, 2)
        self.assertFalse((self.dir / "store").exists())
