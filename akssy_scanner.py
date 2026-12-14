import cv2
import numpy as np
import math
import re
try:
    import zxingcpp
except ImportError:  # OpenCV fallback remains available if the optional wheel is absent.
    zxingcpp = None

from scanner.answer_decoder import decode_answer


# --------------------------------------------------
# 1. DETECT RED MARKERS
# --------------------------------------------------

def red_markers(frame):
    """Detect red circular orientation markers."""

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)

    lower_red_1 = cv2.inRange(
        hsv, np.array([0, 70, 55]), np.array([14, 255, 255])
    )

    lower_red_2 = cv2.inRange(
        hsv, np.array([166, 70, 55]), np.array([180, 255, 255])
    )

    mask = cv2.bitwise_or(lower_red_1, lower_red_2)

    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(
        mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )

    found = []

    for contour in contours:

        area = cv2.contourArea(contour)
        perimeter = cv2.arcLength(contour, True)

        if area < 18 or perimeter <= 0:
            continue

        circularity = 4 * math.pi * area / (perimeter * perimeter)

        if circularity < 0.38:
            continue

        (x, y), radius = cv2.minEnclosingCircle(contour)

        if radius >= 2.5:
            found.append((float(x), float(y), float(radius)))

    return found


# --------------------------------------------------
# 2. VALIDATE STUDENT QR PAYLOAD
# --------------------------------------------------

def _get_student_token(payload):

    if not payload:
        return None

    payload = payload.strip()

    if payload.startswith("PLICKERS:"):
        return payload.split(":", 1)[1].strip() or None

    if payload.startswith("ROTQR:"):
        return payload.split(":", 1)[1].strip() or None

    if re.fullmatch(r"S\d{3,19}", payload):
        return payload

    return None


# --------------------------------------------------
# 3. DECODE MULTIPLE QR CODES USING ZXING-C++
# --------------------------------------------------

def _decode_zxing(image):
    """Decode all QR symbols with ZXing-C++ first and OpenCV as fallback/supplement."""
    results = []

    if zxingcpp is not None:
        try:
            barcodes = zxingcpp.read_barcodes(
                image,
                formats=zxingcpp.BarcodeFormat.QRCode,
                try_rotate=True,
                try_downscale=True
            )
            for barcode in barcodes:
                payload = barcode.text
                if not _get_student_token(payload):
                    continue
                position = barcode.position
                points = np.array([
                    [position.top_left.x, position.top_left.y],
                    [position.top_right.x, position.top_right.y],
                    [position.bottom_right.x, position.bottom_right.y],
                    [position.bottom_left.x, position.bottom_left.y]
                ], dtype=np.float32)
                results.append((payload, points))
        except Exception as error:
            print("ZXing-C++ error; trying OpenCV fallback:", error)

    # OpenCV supplements ZXing results and is also the fallback when the wheel
    # is unavailable or a frame contains a QR that ZXing did not return.
    detector = cv2.QRCodeDetector()
    try:
        success, decoded_info, points, _ = detector.detectAndDecodeMulti(image)
    except cv2.error:
        success, decoded_info, points = False, (), None

    if success and points is not None:
        for payload, quad in zip(decoded_info, points):
            if _get_student_token(payload):
                results.append((payload, np.asarray(quad, dtype=np.float32).reshape(4, 2)))

    try:
        payload, points, _ = detector.detectAndDecode(image)
    except cv2.error:
        payload, points = "", None
    if payload and points is not None and _get_student_token(payload):
        results.append((payload, np.asarray(points, dtype=np.float32).reshape(4, 2)))

    return _unique_quads(results)


# --------------------------------------------------
# 4. REMOVE DUPLICATE QR DETECTIONS
# --------------------------------------------------

def _unique_quads(items):

    unique = []

    for payload, quad in items:

        centre = quad.mean(axis=0)

        duplicate = any(
            np.linalg.norm(centre - old[1].mean(axis=0)) < 18
            for old in unique
        )

        if not duplicate:
            unique.append((payload, quad))

    return unique


# --------------------------------------------------
# 5. FIND MULTIPLE QR CODES
# --------------------------------------------------

def _find_qrs(frame):
    """Find multiple QR cards; tiled recovery helps OpenCV decode dense groups."""
    found = _decode_zxing(frame)

    # Try contrast enhancement on the complete frame before cropping.
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    blurred = cv2.GaussianBlur(enhanced, (0, 0), 1.0)
    sharpened = cv2.addWeighted(enhanced, 1.65, blurred, -0.65, 0)
    if len(found) < 4:
        found.extend(_decode_zxing(sharpened))
    found = _unique_quads(found)

    # Some OpenCV builds return only part of detectAndDecodeMulti results.
    # Decode four overlapping regions and merge their absolute corner points.
    height, width = frame.shape[:2]
    tile_w = max(1, int(width * 0.62))
    tile_h = max(1, int(height * 0.62))
    x_starts = sorted(set([0, max(0, width - tile_w)]))
    y_starts = sorted(set([0, max(0, height - tile_h)]))
    if len(found) < 4:
        for y0 in y_starts:
            for x0 in x_starts:
                crop = frame[y0:min(height, y0 + tile_h), x0:min(width, x0 + tile_w)]
                if crop.size == 0:
                    continue
                for payload, quad in _decode_zxing(crop):
                    shifted = np.asarray(quad, dtype=np.float32).copy()
                    shifted[:, 0] += x0
                    shifted[:, 1] += y0
                    found.append((payload, shifted))

    # One enlarged full-frame attempt is useful when the camera is far away.
    if len(found) < 1 and max(frame.shape[:2]) < 1500:
        scale = 1.5
        enlarged = cv2.resize(sharpened, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        found.extend((payload, quad / scale) for payload, quad in _decode_zxing(enlarged))

    return _unique_quads(found)


# --------------------------------------------------
# 6. DECODE CARD ORIENTATION
# --------------------------------------------------

def _decode_orientation(qr_corners, marker_center):
    """Use the GitHub project's answer decoder: TOP=A, RIGHT=B, BOTTOM=C, LEFT=D."""
    return decode_answer(qr_corners, marker_center)


# --------------------------------------------------
# 7. DETECT CARDS AND ANSWERS
# --------------------------------------------------

def detect_cards(frame):
    """AKSSY multi-QR + red-marker detection with GitHub orientation decoding.

    QR decoding, red-marker segmentation, image enhancement, and duplicate
    suppression remain from AKSSY. The answer direction is decoded with the
    GitHub project's scanner/answer_decoder.py mapping.
    """
    if frame is None:
        return []

    markers = red_markers(frame)
    qr_codes = _find_qrs(frame)
    cards = []
    for payload, quad in qr_codes:
        points = np.asarray(quad, dtype=np.float32).reshape(4, 2)
        token = _get_student_token(payload)
        if token:
            cards.append({"token": token, "points": points})

    # Build all geometrically plausible QR-marker pairs, then greedily assign
    # the nearest pair first so one red marker cannot serve two cards.
    possible = []
    for qi, card in enumerate(cards):
        points = card["points"]
        centre = points.mean(axis=0)
        width = (np.linalg.norm(points[1] - points[0]) +
                 np.linalg.norm(points[2] - points[1])) / 2.0
        if width <= 1:
            continue
        for mi, (mx, my, radius) in enumerate(markers):
            marker = (float(mx), float(my))
            distance = float(np.linalg.norm(np.asarray(marker) - centre))
            normalized_distance = distance / width
            if not 0.45 <= normalized_distance <= 1.65:
                continue
            answer = _decode_orientation(points, marker)
            if answer is None:
                continue
            possible.append((normalized_distance, qi, mi, answer, marker))

    possible.sort(key=lambda item: item[0])
    used_qrs, used_markers, matches = set(), set(), {}
    for distance, qi, mi, answer, marker in possible:
        if qi in used_qrs or mi in used_markers:
            continue
        used_qrs.add(qi)
        used_markers.add(mi)
        matches[qi] = (answer, marker)

    results = []
    for qi, card in enumerate(cards):
        points = card["points"]
        answer, marker = matches.get(qi, (None, None))
        results.append({
            "token": card["token"],
            "answer": answer,
            "points": [[round(float(x), 1), round(float(y), 1)] for x, y in points],
            "is_plickers": True,
            "marker_found": marker is not None,
            "marker_center": marker,
        })
    return results
