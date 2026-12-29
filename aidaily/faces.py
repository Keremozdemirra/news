"""Faces in a candidate picture, by the YuNet model (vendor/yunet). The skin finder in focus.py places crops; it is blind on
most upright portraits, so it cannot say who can be recognised. Without the model (no library, a damaged file) find() is None,
the picker behaves as before and the log says so once."""
import hashlib
import os
from functools import lru_cache
from pathlib import Path

MODEL = Path(__file__).resolve().parent.parent / "vendor" / "yunet" / "face_detection_yunet_2023mar.onnx"
SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
SHARE = 0.08        # the face's height as a share of the picture's
TURNED = 0.5        # how far the nose stands from between the eyes, in eye distances: about 45 degrees (an assumption)
SECOND = 0.6        # a second face this large beside the first makes two main people
_LONG_SIDE = 640


@lru_cache(maxsize=1)
def _detector():
    env = dict(os.environ)
    try:
        import cv2
        # importing cv2 rewrites LD_LIBRARY_PATH on Linux, and Chrome and ffmpeg run from this process (CI's guard caught it)
        for added in set(os.environ) - set(env):
            del os.environ[added]
        os.environ.update(env)
        if hashlib.sha256(MODEL.read_bytes()).hexdigest() != SHA256:
            raise ValueError("the model file is not the pinned one")
        return cv2, cv2.FaceDetectorYN.create(str(MODEL), "", (_LONG_SIDE, _LONG_SIDE), 0.7)
    except Exception as e:  # noqa: BLE001  no model: the old check decides, and the run says why
        print(f"::warning::face model not loaded ({type(e).__name__}: {e}); pictures of people are checked by the old skin finder", flush=True)
        return None


def find(path):
    """[(height share, turned)] of the faces in the picture, largest first; None when the model cannot say."""
    loaded = _detector()
    if not loaded:
        return None
    cv2, net = loaded
    try:
        image = cv2.imread(str(path))
        height, width = image.shape[:2]
        scale = min(1.0, _LONG_SIDE / max(height, width))
        small = cv2.resize(image, (round(width * scale), round(height * scale)))
        net.setInputSize((small.shape[1], small.shape[0]))
        rows = net.detect(small)[1]
    except Exception as e:  # noqa: BLE001  an unreadable picture is the old check's to judge
        print(f"::warning::face model could not read {Path(path).name}: {type(e).__name__}", flush=True)
        return None
    found = []
    for row in [] if rows is None else rows:
        # x, y, w, h, then the right eye, left eye, nose tip and mouth corners as x, y pairs
        (rx, ry, lx, ly, nx, ny) = (float(v) for v in row[4:10])
        ex, ey = lx - rx, ly - ry
        eyes = ex * ex + ey * ey
        turned = abs((nx - (rx + lx) / 2) * ex + (ny - (ry + ly) / 2) * ey) / eyes if eyes else 1.0
        found.append((float(row[3]) / small.shape[0], turned))
    return sorted(found, reverse=True)


def problem(found):
    """Why this is no picture of one recognisable person, or "" when it is."""
    if not found or found[0][0] < SHARE:
        return "no face large enough to recognise"
    if found[0][1] > TURNED:
        return "the face is turned away"
    if len(found) > 1 and found[1][0] >= SECOND * found[0][0]:
        return "two main people"
    return ""
