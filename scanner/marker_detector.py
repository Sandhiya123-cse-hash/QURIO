"""ArUco marker detector compatibility wrapper (no red marker required)."""
import cv2
import numpy as np
from config import ARUCO_DICTIONARY


class MarkerDetector:
    def __init__(self, min_radius=3, max_radius=None):
        self.dictionary = cv2.aruco.getPredefinedDictionary(ARUCO_DICTIONARY)
        try:
            self.detector = cv2.aruco.ArucoDetector(self.dictionary, cv2.aruco.DetectorParameters())
        except AttributeError:
            self.detector = None
            self.parameters = cv2.aruco.DetectorParameters_create()

    def detect_markers(self, frame):
        if frame is None:
            return []
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        if self.detector is not None:
            corners, ids, _ = self.detector.detectMarkers(gray)
        else:
            corners, ids, _ = cv2.aruco.detectMarkers(gray, self.dictionary, parameters=self.parameters)
        if ids is None:
            return []
        output = []
        for points, marker_id in zip(corners, ids.flatten()):
            pts = np.asarray(points).reshape(4, 2)
            center = np.mean(pts, axis=0)
            output.append({"id": int(marker_id), "center": tuple(center), "corners": pts.tolist()})
        return output

    def draw_markers(self, frame, markers):
        output = frame.copy()
        for marker in markers:
            pts = np.asarray(marker["corners"], dtype=np.int32)
            cv2.polylines(output, [pts], True, (0, 200, 0), 2)
            cv2.putText(output, str(marker["id"]), tuple(pts[0]), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 150, 0), 2)
        return output


def detect_red_markers(frame):
    """Legacy function name; returns ArUco detections, never red-dot detections."""
    return MarkerDetector().detect_markers(frame)
