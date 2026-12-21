"""Decode card orientation from the ordered corners of an ArUco marker.

Printed marker top edge pointing right = A; clockwise rotations map B, C, D.
"""
import math


def decode_answer(marker_corners, marker_center=None):
    """Return A/B/C/D from OpenCV ArUco's ordered four corners.

    OpenCV returns corners in marker-coordinate order. The vector corner 0 -> 1
    is the marker's printed top edge. Image y increases downwards, so positive
    atan2 angle corresponds to clockwise rotation.
    """
    if isinstance(marker_corners, str) and marker_center is None:
        directions = {"TOP": "A", "RIGHT": "B", "BOTTOM": "C", "LEFT": "D"}
        value = directions.get(marker_corners.strip().upper())
        if value is None:
            raise ValueError("Direction must be TOP, RIGHT, BOTTOM, or LEFT.")
        return value
    try:
        points = marker_corners
        if hasattr(points, "shape"):
            points = points.reshape(4, 2)
        else:
            points = list(points)
        if len(points) != 4:
            return None
        p0, p1 = points[0], points[1]
        dx = float(p1[0]) - float(p0[0])
        dy = float(p1[1]) - float(p0[1])
        if math.hypot(dx, dy) < 1e-6:
            return None
        angle = math.degrees(math.atan2(dy, dx)) % 360.0
        # Nearest clockwise quarter-turn. Keep boundaries at +/-45 degrees.
        sector = int(math.floor((angle + 45.0) / 90.0)) % 4
        return ("A", "B", "C", "D")[sector]
    except (TypeError, ValueError, IndexError, AttributeError):
        return None
