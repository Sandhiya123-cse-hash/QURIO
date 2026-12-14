import cv2
import numpy as np


# Store the latest answer for each student.
_LATEST_ANSWERS = {}


def reset_session():
    """Clear previous answers when a new session starts."""
    _LATEST_ANSWERS.clear()


def latest_answer(student_token):
    """Get the latest answer of a student."""
    return _LATEST_ANSWERS.get(str(student_token))


def _as_points(qr_corners):
    """Convert QR corners into a valid NumPy array."""

    points = np.asarray(
        qr_corners,
        dtype=np.float32
    ).reshape(4, 2)

    if not np.isfinite(points).all():
        raise ValueError("Invalid QR corner coordinates")

    return points


def _marker_to_qr_coordinates(qr_corners, marker_center):
    """
    Convert marker position into QR-relative coordinates.

    Required QR corner order:
    TL, TR, BR, BL.
    """

    corners = _as_points(qr_corners)

    marker = np.asarray(
        marker_center,
        dtype=np.float32
    ).reshape(1, 1, 2)

    canonical = np.array(
        [
            [0, 0],
            [1, 0],
            [1, 1],
            [0, 1]
        ],
        dtype=np.float32
    )

    transform = cv2.getPerspectiveTransform(
        corners,
        canonical
    )

    mapped = cv2.perspectiveTransform(
        marker,
        transform
    )[0, 0]

    return float(mapped[0]), float(mapped[1])


def detect_orientation(
    qr_corners,
    marker_center,
    min_outside_distance=0.025,
    diagonal_margin=0.12
):
    """
    Detect answer using marker position relative to QR.

    TOP    = A
    RIGHT  = B
    BOTTOM = C
    LEFT   = D
    """

    u, v = _marker_to_qr_coordinates(
        qr_corners,
        marker_center
    )

    outside = {
        "A": -v,
        "B": u - 1.0,
        "C": v - 1.0,
        "D": -u
    }

    answer = max(
        outside,
        key=outside.get
    )

    strongest = outside[answer]

    # Marker must be outside the QR boundary.
    if strongest < min_outside_distance:
        return None

    sorted_values = sorted(
        outside.values(),
        reverse=True
    )

    # Reject ambiguous corner positions.
    if (
        strongest - sorted_values[1]
        < diagonal_margin
    ):
        return None

    return answer


def match_markers(
    qr_cards,
    markers,
    min_distance=0.025,
    diagonal_margin=0.12
):
    """
    Associate circular markers with QR cards.

    qr_cards format:
    [
        {
            "token": "student001",
            "corners": qr_corners
        }
    ]

    markers format:
    [
        (marker_x, marker_y),
        (marker_x, marker_y)
    ]
    """

    qr_cards = list(qr_cards)
    markers = [
        np.asarray(marker, dtype=np.float32).reshape(2)
        for marker in markers
    ]

    possible_matches = []

    for qr_index, card in enumerate(qr_cards):

        token = str(card["token"])
        corners = _as_points(card["corners"])

        centre = corners.mean(axis=0)

        width = (
            np.linalg.norm(corners[1] - corners[0])
            + np.linalg.norm(corners[2] - corners[1])
        ) / 2.0

        if width <= 1:
            continue

        for marker_index, marker in enumerate(markers):

            answer = detect_orientation(
                corners,
                marker,
                min_outside_distance=min_distance,
                diagonal_margin=diagonal_margin
            )

            if answer is None:
                continue

            distance = (
                np.linalg.norm(marker - centre) / width
            )

            if not 0.45 <= distance <= 1.65:
                continue

            possible_matches.append(
                (
                    distance,
                    qr_index,
                    marker_index,
                    token,
                    answer
                )
            )

    # Closest valid pairs first.
    possible_matches.sort(
        key=lambda item: item[0]
    )

    used_qrs = set()
    used_markers = set()

    results = {}

    for (
        distance,
        qr_index,
        marker_index,
        token,
        answer
    ) in possible_matches:

        if qr_index in used_qrs:
            continue

        if marker_index in used_markers:
            continue

        used_qrs.add(qr_index)
        used_markers.add(marker_index)

        # Replace previous answer.
        results[token] = answer
        _LATEST_ANSWERS[token] = answer

    return results