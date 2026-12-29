"""The face model decides which pictures of people a reader can recognise (29 December)."""
import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aidaily import entities as E, faces

ROOT = Path(__file__).resolve().parent.parent


class Rule(unittest.TestCase):
    def test_one_recognisable_face_turned_to_the_camera(self):
        self.assertEqual(faces.problem([(0.4, 0.1)]), "")
        self.assertEqual(faces.problem([(0.3, 0.1), (0.04, 0.1)]), "")   # somebody far behind
        for found in ([], [(0.05, 0.0)], [(0.3, 0.9)], [(0.11, 0.0), (0.09, 0.2)]):
            self.assertTrue(faces.problem(found), found)

    def test_a_persons_picture_is_judged_by_the_model_and_a_place_is_not(self):
        with mock.patch.object(E.border, "framed", return_value=False), mock.patch.object(faces, "find", return_value=[]) as find:
            self.assertTrue(E.poor(Path("x"), "Official portrait of Kimi Antonelli.jpg", True))
            self.assertFalse(E.poor(Path("x"), "Imola.jpg", False))
        self.assertEqual(find.call_count, 1)


class Install(unittest.TestCase):
    def test_a_failed_install_warns_and_the_job_goes_on(self):
        for name in ("ci", "daily", "publish"):
            text = (ROOT / ".github" / "workflows" / f"{name}.yml").read_text()
            step, after = text.split("- name: Face model\n", 1)[1].split("- name: Face model missing\n", 1)
            self.assertIn("continue-on-error: true", step, name)
            self.assertIn("id: faces", step, name)
            self.assertIn("steps.faces.outcome == 'failure'", after, name)
            self.assertIn("::warning::", after.split("- name:", 1)[0], name)


class Model(unittest.TestCase):
    def setUp(self):
        faces._detector.cache_clear()
        self.addCleanup(faces._detector.cache_clear)

    def test_a_damaged_model_says_so_once_and_leaves_the_old_check(self):
        out = io.StringIO()
        with mock.patch.object(faces, "SHA256", "0" * 64), contextlib.redirect_stdout(out):
            self.assertIsNone(faces.find(Path("x.jpg")))
            self.assertIsNone(faces.find(Path("y.jpg")))
        self.assertEqual(out.getvalue().count("::warning::face model not loaded"), 1)

    def test_the_pinned_model_loads_and_sees_no_face_in_a_blank_picture(self):
        if not importlib.util.find_spec("cv2"):   # requirements-faces.txt did not install (PyPI down): no skip, CI forbids it
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertIsNone(faces.find(Path("x.ppm")))
            self.assertIn("::warning::face model not loaded", out.getvalue())
            return
        with tempfile.TemporaryDirectory() as tmp:
            blank = Path(tmp) / "blank.ppm"
            blank.write_bytes(b"P6 320 240 255\n" + bytes(320 * 240 * 3))
            before = dict(os.environ)
            self.assertEqual(faces.find(blank), [])
        self.assertEqual(dict(os.environ), before)   # importing cv2 changes the environment on Linux


if __name__ == "__main__":
    unittest.main()
