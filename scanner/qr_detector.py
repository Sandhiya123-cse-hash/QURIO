"""Backward-compatible detector module; QR detection is replaced by ArUco."""
import cv2
import numpy as np
from config import ARUCO_DICTIONARY


def decode_student_id(marker_id):
    try:
        value = int(marker_id) + 1
        return f"S{value:03d}" if value > 0 else None
    except (TypeError, ValueError):
        return None


def classify_student_payload(payload):
    if isinstance(payload, (int, np.integer)):
        return decode_student_id(payload), "student_id"
    if isinstance(payload, str) and payload.startswith("S") and payload[1:].isdigit():
        return payload, "student_id"
    return None, None


def detect_multiple_qr(frame):
    """Legacy function name; returns student IDs detected from ArUco markers."""
    return [item["token"] for item in QRDetector().detect_multiple(frame)]


class QRDetector:
    """Legacy class name retained for imports; detects ArUco markers now."""
    def __init__(self):
        self.dictionary = cv2.aruco.getPredefinedDictionary(ARUCO_DICTIONARY)
        try:
            self.detector = cv2.aruco.ArucoDetector(self.dictionary, cv2.aruco.DetectorParameters())
        except AttributeError:
            self.detector = None
            self.parameters = cv2.aruco.DetectorParameters_create()

    def detect_multiple(self, frame: np.ndarray) -> list[dict]:
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return []
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        if self.detector is not None:
            corners, ids, _ = self.detector.detectMarkers(gray)
        else:
            corners, ids, _ = cv2.aruco.detectMarkers(gray, self.dictionary, parameters=self.parameters)
        if ids is None:
            return []
        output = []
        for corner, marker_id in zip(corners, ids.flatten()):
            pts = np.asarray(corner, dtype=np.float32).reshape(4, 2)
            center = np.mean(pts, axis=0)
            sid = int(marker_id) + 1
            output.append({
                "payload": int(marker_id),
                "token": f"S{sid:03d}",
                "identifier_type": "student_id",
                "corners": pts,
                "center": (float(center[0]), float(center[1])),
                "size": float(max(np.linalg.norm(pts[0]-pts[2]), np.linalg.norm(pts[1]-pts[3])))
            })
        return output
