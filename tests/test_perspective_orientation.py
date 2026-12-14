import numpy as np
import pytest

from orientation.orientation_detector import detect_orientation, match_markers


@pytest.fixture
def qr_corners():
    # ZXing corner order: top-left, top-right, bottom-right, bottom-left.
    return np.array(
        [[100, 100], [200, 100], [200, 200], [100, 200]],
        dtype=np.float32,
    )


@pytest.mark.parametrize(
    "marker, expected",
    [
        ((150, 70), "A"),
        ((230, 150), "B"),
        ((150, 230), "C"),
        ((70, 150), "D"),
        ((225, 75), None),  # ambiguous diagonal must not be guessed
    ],
)
def test_perspective_orientation(qr_corners, marker, expected):
    assert detect_orientation(qr_corners, marker) == expected


@pytest.mark.parametrize(
    "marker, expected",
    [
        ((150, 70), "A"),
        ((230, 150), "B"),
        ((150, 230), "C"),
        ((70, 150), "D"),
    ],
)
def test_marker_is_matched_to_its_own_qr(qr_corners, marker, expected):
    matches = match_markers(
        [{"token": "student-1", "corners": qr_corners}],
        [marker],
    )
    assert matches == {"student-1": expected}
