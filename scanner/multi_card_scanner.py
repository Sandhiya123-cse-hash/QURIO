"""Multi-ArUco scanner adapter preserving the existing Flask response shape."""
import numpy as np
from akssy_scanner import detect_cards


class MultiCardScanner:
    def scan_frame(self, frame, include_unresolved=False):
        if frame is None:
            return []
        results = []
        for item in detect_cards(frame):
            answer = item.get("answer")
            if answer not in ("A", "B", "C", "D") and not include_unresolved:
                continue
            pts = np.asarray(item["points"], dtype=np.float32)
            results.append({
                "student_token": item["token"],
                "identifier_type": "student_id",
                "answer": answer,
                "qr_center": tuple(map(float, np.mean(pts, axis=0))),
                "points": item["points"],
                "marker_found": True,
                "marker_center": item.get("marker_center"),
                "marker_id": item["marker_id"],
                "is_aruco": True,
            })
        return results

    def draw_results(self, frame, results):
        output = frame.copy()
        for result in results:
            x, y = map(int, result["qr_center"])
            import cv2
            cv2.putText(output, result.get("answer") or "?", (x, y - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 180, 0), 2)
        return output
