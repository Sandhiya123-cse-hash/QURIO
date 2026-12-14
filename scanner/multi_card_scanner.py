"""Adapter around AKSSY multi-QR detection and the GitHub answer decoder."""
import re
import numpy as np

from akssy_scanner import detect_cards


class MultiCardScanner:
    """Scan visible cards and retain each QR polygon for the browser overlay."""

    def scan_frame(self, frame, include_unresolved=False):
        if frame is None:
            return []

        detections = detect_cards(frame)
        results = []
        for item in detections:
            student_token = item.get("token")
            if not student_token:
                continue
            answer = item.get("answer")
            if answer not in ("A", "B", "C", "D") and not include_unresolved:
                continue
            identifier_type = (
                "student_id"
                if re.fullmatch(r"S\d{3,19}", str(student_token))
                else "token"
            )
            results.append({
                "student_token": str(student_token),
                "identifier_type": identifier_type,
                "answer": answer,
                "qr_center": tuple(map(float, np.mean(item["points"], axis=0))),
                "points": item.get("points"),
                "marker_found": bool(item.get("marker_found")),
                "marker_center": item.get("marker_center"),
            })
        return results

    def draw_results(self, frame, results):
        """Draw QR centres and decoded answers without changing the input."""
        import cv2
        output = frame.copy()
        for result in results:
            x, y = map(int, result["qr_center"])
            cv2.putText(output, result.get("answer") or "?", (x, y - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 180, 0), 2)
        return output
