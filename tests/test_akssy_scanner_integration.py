import cv2
import numpy as np
import qrcode
import pytest

from scanner.multi_card_scanner import MultiCardScanner


def make_card_frame(payload="PLICKERS:demo-token-123", direction="TOP"):
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    qr_image = np.asarray(
        qr.make_image(fill_color="black", back_color="white").convert("RGB")
    )[:, :, ::-1].copy()
    qr_image = cv2.resize(qr_image, (400, 400))

    frame = np.full((700, 700, 3), 255, dtype=np.uint8)
    frame[180:580, 150:550] = qr_image
    positions = {
        "TOP": (350, 100),
        "RIGHT": (610, 380),
        "BOTTOM": (350, 660),
        "LEFT": (90, 380),
    }
    cv2.circle(frame, positions[direction], 18, (0, 0, 255), -1)
    return frame


@pytest.mark.parametrize(
    "direction, expected",
    [("TOP", "A"), ("RIGHT", "B"), ("BOTTOM", "C"), ("LEFT", "D")],
)
def test_akssy_scanner_uses_github_orientation_mapping(direction, expected):
    results = MultiCardScanner().scan_frame(make_card_frame(direction=direction))
    assert len(results) == 1
    assert results[0]["student_token"] == "demo-token-123"
    assert results[0]["identifier_type"] == "token"
    assert results[0]["answer"] == expected


def test_scanner_recovers_four_cards_in_one_frame_with_all_directions():
    from akssy_scanner import detect_cards

    frame = np.full((1500, 1800, 3), 255, dtype=np.uint8)
    tokens = ["ABCD1234", "EFGH5678", "JKLM2345", "NPQR6789"]
    answers = ["A", "B", "C", "D"]
    centres = [(480, 420), (1320, 420), (480, 1120), (1320, 1120)]
    offsets = {"A": (0, -300), "B": (300, 0), "C": (0, 300), "D": (-300, 0)}

    for token, answer, (cx, cy) in zip(tokens, answers, centres):
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=16,
            border=4,
        )
        qr.add_data("ROTQR:" + token, optimize=0)
        qr.make(fit=False)
        qr_image = np.asarray(
            qr.make_image(fill_color="black", back_color="white").convert("RGB")
        )[:, :, ::-1].copy()
        qr_image = cv2.resize(qr_image, (420, 420), interpolation=cv2.INTER_NEAREST)
        x, y = cx - 210, cy - 210
        frame[y:y + 420, x:x + 420] = qr_image
        dx, dy = offsets[answer]
        cv2.circle(frame, (cx + dx, cy + dy), 24, (0, 0, 255), -1)

    detections = detect_cards(frame)
    assert len(detections) == 4
    assert {item["token"]: item["answer"] for item in detections} == dict(zip(tokens, answers))
