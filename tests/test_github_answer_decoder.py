import pytest
from scanner.answer_decoder import decode_answer

QR = [(100, 100), (200, 100), (200, 200), (100, 200)]

@pytest.mark.parametrize("marker, expected", [
    ((150, 50), "A"),
    ((250, 150), "B"),
    ((150, 250), "C"),
    ((50, 150), "D"),
])
def test_github_direction_mapping(marker, expected):
    assert decode_answer(QR, marker) == expected

@pytest.mark.parametrize("direction, expected", [
    ("TOP", "A"), ("RIGHT", "B"), ("BOTTOM", "C"), ("LEFT", "D")
])
def test_direction_names(direction, expected):
    assert decode_answer(direction) == expected
