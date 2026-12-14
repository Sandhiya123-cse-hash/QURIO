"""GitHub project's answer-orientation decoder.

Mapping: TOP=A, RIGHT=B, BOTTOM=C, LEFT=D.
This is deliberately kept separate from QR detection so the AKSSY
multi-QR scanner can reuse this exact orientation rule.
"""
import math

_MARKER_CENTER_NOT_PROVIDED = object()

def decode_answer(qr_corners, marker_center=_MARKER_CENTER_NOT_PROVIDED):
    if marker_center is _MARKER_CENTER_NOT_PROVIDED:
        if not isinstance(qr_corners, str):
            return None
        directions = {"TOP": "A", "RIGHT": "B", "BOTTOM": "C", "LEFT": "D"}
        answer = directions.get(qr_corners.strip().upper())
        if answer is None:
            raise ValueError("Direction must be TOP, RIGHT, BOTTOM, or LEFT.")
        return answer
    if qr_corners is None or marker_center is None:
        return None
    try:
        points = list(qr_corners)
        if len(points) != 4:
            return None
        cx = sum(float(p[0]) for p in points) / 4.0
        cy = sum(float(p[1]) for p in points) / 4.0
        dx = float(marker_center[0]) - cx
        dy = float(marker_center[1]) - cy
        if math.hypot(dx, dy) < 1e-6:
            return None
        angle = math.degrees(math.atan2(dx, -dy))
        sector = int(math.floor((angle + 45.0) / 90.0)) % 4
        return ["A", "B", "C", "D"][sector]
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return None
