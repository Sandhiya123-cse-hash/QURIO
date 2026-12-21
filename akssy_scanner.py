"""ArUco multi-card scanner. No QR decoding and no red-dot detection."""
import cv2
import numpy as np
from config import ARUCO_DICTIONARY
from scanner.answer_decoder import decode_answer

_ARUCO_DICT = cv2.aruco.getPredefinedDictionary(ARUCO_DICTIONARY)
try:
    _PARAMS = cv2.aruco.DetectorParameters()
    _DETECTOR = cv2.aruco.ArucoDetector(_ARUCO_DICT, _PARAMS)
except AttributeError:  # OpenCV compatibility
    _DETECTOR = None
    _PARAMS = cv2.aruco.DetectorParameters_create()


def detect_cards(frame):
    """Return each visible ArUco marker as a student identity + orientation."""
    if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
        return []
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    if _DETECTOR is not None:
        corners, ids, _rejected = _DETECTOR.detectMarkers(gray)
    else:
        corners, ids, _rejected = cv2.aruco.detectMarkers(gray, _ARUCO_DICT, parameters=_PARAMS)
    if ids is None:
        return []
    results = []
    seen = set()
    for corner, raw_id in zip(corners, ids.flatten()):
        marker_id = int(raw_id)
        if marker_id in seen:
            continue
        seen.add(marker_id)
        pts = np.asarray(corner, dtype=np.float32).reshape(4, 2)
        # Database student IDs are one-based; dictionary IDs are zero-based.
        student_id = marker_id + 1
        answer = decode_answer(pts)
        results.append({
            "token": f"S{student_id:03d}",
            "student_id": student_id,
            "identifier_type": "student_id",
            "answer": answer,
            "points": [[round(float(x), 1), round(float(y), 1)] for x, y in pts],
            "is_aruco": True,
            "marker_found": True,
            "marker_id": marker_id,
            "marker_center": tuple(np.mean(pts, axis=0).astype(float)),
        })
    return results


# Backwards-compatible names for older imports. They now detect ArUco markers.
def red_markers(_frame):
    return []


def _find_qrs(frame):
    return [(item["token"], np.asarray(item["points"], dtype=np.float32))
            for item in detect_cards(frame)]
