
"""
qr_detector.py

Detects and decodes multiple RotQR student cards
from a single camera frame using OpenCV.
"""

import json
import re

import cv2
import numpy as np
from typing import Optional


def decode_student_id(qr_data):
    """Decode a legacy raw or JSON student ID without changing RotQR scanning."""
    if not isinstance(qr_data, str) or not qr_data.strip():
        return None
    value = qr_data.strip()
    if value.startswith("ROTQR:"):
        token = value[len("ROTQR:"):].strip()
        return token or None
    if value.startswith("{"):
        try:
            student_id = json.loads(value).get("student_id")
        except (json.JSONDecodeError, AttributeError):
            return None
        decoded = str(student_id).strip() if student_id is not None else ""
        return decoded or None
    return value


def classify_student_payload(payload):
    """Return the identifier and lookup type for supported card payloads."""
    if not isinstance(payload, str):
        return None, None
    value = payload.strip()
    if value.startswith("ROTQR:"):
        token = value[len("ROTQR:"):].strip()
        return (token, "token") if token else (None, None)
    if re.fullmatch(r"S\d{3,19}", value):
        student_id = int(value[1:])
        if 0 < student_id <= 9223372036854775807:
            return value, "student_id"
    return None, None


def detect_multiple_qr(frame):
    """Return decoded legacy student IDs from a frame."""
    if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
        return []
    detector = cv2.QRCodeDetector()
    try:
        success, decoded_info, _, _ = detector.detectAndDecodeMulti(frame)
    except cv2.error:
        success, decoded_info = False, ()
    if success:
        results = []
        for value in decoded_info:
            student_id = decode_student_id(value)
            if student_id:
                results.append(student_id)
        return results
    try:
        value, _, _ = detector.detectAndDecode(frame)
    except cv2.error:
        return []
    student_id = decode_student_id(value)
    return [student_id] if student_id else []


class QRDetector:
    """Detect and decode multiple short-ID or legacy ROTQR cards."""

    def __init__(self):
        self.detector = cv2.QRCodeDetector()

    def detect_multiple(self, frame: np.ndarray) -> list[dict]:
        """
        Detect multiple QR codes in one frame.

        Returns:
            A list of dictionaries containing:
            - payload
            - token
            - corners
            - center
            - size
        """

        if frame is None or frame.size == 0:
            return []

        decoded = []
        candidates = []

        def add_result(payload, corners):
            identifier, identifier_type = classify_student_payload(payload)
            if not identifier:
                return
            points = np.asarray(corners, dtype=np.float32)
            if points.shape != (4, 2):
                return
            center = np.mean(points, axis=0)
            qr_size = max(
                np.linalg.norm(points[0] - points[2]),
                np.linalg.norm(points[1] - points[3])
            )
            if qr_size <= 0:
                return
            if any(
                (
                    item["token"] == identifier
                    and item["identifier_type"] == identifier_type
                )
                or np.linalg.norm(np.asarray(item["center"]) - center) < qr_size * 0.25
                for item in decoded
            ):
                return
            decoded.append({
                "payload": payload,
                "token": identifier,
                "identifier_type": identifier_type,
                "corners": points,
                "center": (float(center[0]), float(center[1])),
                "size": float(qr_size)
            })

        def add_candidates(points):
            if points is None:
                return
            for qr_points in np.asarray(points):
                corners = np.asarray(qr_points, dtype=np.float32).reshape(-1, 2)
                if corners.shape == (4, 2) and not any(
                    np.linalg.norm(
                        np.mean(existing, axis=0) - np.mean(corners, axis=0)
                    ) < max(
                        np.linalg.norm(existing[0] - existing[2]),
                        np.linalg.norm(existing[1] - existing[3])
                    ) * 0.25
                    for existing in candidates
                ):
                    candidates.append(corners)

        def decode_multi(image):
            try:
                success, payloads, points, _ = self.detector.detectAndDecodeMulti(image)
            except cv2.error:
                return
            if points is None:
                return
            add_candidates(points)
            if success:
                for payload, qr_points in zip(payloads, points):
                    add_result(payload, qr_points)

        decode_multi(frame)

        if not candidates or len(decoded) < len(candidates):
            try:
                found, points = self.detector.detectMulti(frame)
            except cv2.error:
                found, points = False, None
            if found:
                add_candidates(points)

        if not candidates or len(decoded) < len(candidates):
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            enhanced = cv2.createCLAHE(
                clipLimit=2.0,
                tileGridSize=(8, 8)
            ).apply(gray)
            adaptive = cv2.adaptiveThreshold(
                enhanced,
                255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY,
                31,
                7
            )
            for prepared in (gray, enhanced, adaptive):
                decode_multi(prepared)
                if len(decoded) >= len(candidates) and decoded:
                    break

        for corners in candidates:
            if any(
                np.linalg.norm(np.asarray(item["center"]) - np.mean(corners, axis=0))
                < item["size"] * 0.25
                for item in decoded
            ):
                continue
            edge_lengths = [
                np.linalg.norm(corners[index] - corners[(index + 1) % 4])
                for index in range(4)
            ]
            side = max(1, round(max(edge_lengths)))
            target_side = max(320, min(960, side * 2))
            destination = np.array([
                [0, 0],
                [target_side - 1, 0],
                [target_side - 1, target_side - 1],
                [0, target_side - 1]
            ], dtype=np.float32)
            try:
                transform = cv2.getPerspectiveTransform(corners, destination)
                rectified = cv2.warpPerspective(
                    frame,
                    transform,
                    (target_side, target_side),
                    borderMode=cv2.BORDER_CONSTANT,
                    borderValue=(255, 255, 255)
                )
                rectified = cv2.copyMakeBorder(
                    rectified,
                    target_side // 12,
                    target_side // 12,
                    target_side // 12,
                    target_side // 12,
                    cv2.BORDER_CONSTANT,
                    value=(255, 255, 255)
                )
                payload, _, _ = self.detector.detectAndDecode(rectified)
                if not payload:
                    rectified_gray = cv2.cvtColor(rectified, cv2.COLOR_BGR2GRAY)
                    payload, _, _ = self.detector.detectAndDecode(rectified_gray)
            except cv2.error:
                continue
            add_result(payload, corners)

        if not decoded:
            try:
                payload, points, _ = self.detector.detectAndDecode(frame)
            except cv2.error:
                return []
            if points is not None:
                add_result(payload, points)

        return decoded

    def detect_single(self, frame: np.ndarray) -> Optional[dict]:
        """
        Detect the first valid ROTQR code in a frame.
        Useful for individual QR testing.
        """

        results = self.detect_multiple(frame)

        return results[0] if results else None

    def draw_detections(
        self,
        frame: np.ndarray,
        detections: list[dict]
    ) -> np.ndarray:
        """
        Draw QR boundaries and decoded payloads
        for debugging purposes.
        """

        output = frame.copy()

        for detection in detections:

            corners = detection["corners"].astype(np.int32)

            # Draw QR boundary.
            cv2.polylines(
                output,
                [corners],
                True,
                (0, 255, 0),
                2
            )

            center_x, center_y = map(
                int, detection["center"]
            )

            # Draw centre point.
            cv2.circle(
                output,
                (center_x, center_y),
                5,
                (255, 0, 0),
                -1
            )

            # Display QR payload.
            cv2.putText(
                output,
                detection["payload"],
                (center_x - 60, center_y - 15),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 255, 0),
                2
            )

        return output
