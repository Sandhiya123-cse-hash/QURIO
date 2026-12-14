
import cv2
import numpy as np
import qrcode

from scanner.qr_detector import (
    QRDetector,
    classify_student_payload,
    decode_student_id,
    detect_multiple_qr
)
from scanner.multi_card_scanner import MultiCardScanner


def create_qr(student_id):

    qr = qrcode.make(student_id)

    qr = qr.convert("RGB")

    image = np.array(qr)

    return cv2.cvtColor(
        image,
        cv2.COLOR_RGB2BGR
    )


def test_unique_student_id():

    qr_data = "STUDENT001"

    student_id = decode_student_id(qr_data)

    assert student_id == "STUDENT001"


def test_json_student_id():

    qr_data = '{"student_id": "STUDENT025"}'

    student_id = decode_student_id(qr_data)

    assert student_id == "STUDENT025"


def test_invalid_qr_data():

    student_id = decode_student_id("")

    assert student_id is None


def test_short_qr_payload_is_classified_as_database_student_id():
    identifier, identifier_type = classify_student_payload("S042")

    assert identifier == "S042"
    assert identifier_type == "student_id"
    assert classify_student_payload("S000") == (None, None)


def test_multiple_qr_detection():

    qr1 = create_qr("STUDENT001")
    qr2 = create_qr("STUDENT002")
    qr3 = create_qr("STUDENT003")

    separator = np.ones(
        (qr1.shape[0], 30, 3),
        dtype=np.uint8
    ) * 255

    combined = np.hstack([
        qr1,
        separator,
        qr2,
        separator,
        qr3
    ])

    detector = cv2.QRCodeDetector()

    success, decoded_info, points, _ = (
        detector.detectAndDecodeMulti(combined)
    )

    assert success

    detected_ids = [
        value for value in decoded_info if value
    ]

    assert len(detected_ids) == 3

    assert set(detected_ids) == {
        "STUDENT001",
        "STUDENT002",
        "STUDENT003"
    }


def test_batch_detection_function():

    image = create_qr("STUDENT001")

    results = detect_multiple_qr(image)

    assert isinstance(results, list)


def test_project_detector_decodes_multiple_student_cards():
    cards = []
    for token in ("student-one", "student-two", "student-three"):
        qr = qrcode.QRCode(
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=8,
            border=4
        )
        qr.add_data(f"ROTQR:{token}")
        qr.make(fit=True)
        cards.append(cv2.cvtColor(np.array(qr.make_image().convert("RGB")), cv2.COLOR_RGB2BGR))

    separator = np.full((cards[0].shape[0], 24, 3), 255, dtype=np.uint8)
    frame = np.hstack((cards[0], separator, cards[1], separator, cards[2]))

    results = QRDetector().detect_multiple(frame)

    assert {item["token"] for item in results} == {
        "student-one",
        "student-two",
        "student-three"
    }


def test_project_detector_decodes_short_student_id():
    image = create_qr("S042")

    results = QRDetector().detect_multiple(image)

    assert len(results) == 1
    assert results[0]["token"] == "S042"
    assert results[0]["identifier_type"] == "student_id"


def test_project_detector_returns_empty_for_invalid_frame():
    assert QRDetector().detect_multiple(np.zeros((0, 0, 3), dtype=np.uint8)) == []


def test_scanner_processes_each_card_and_decodes_top_orientation():
    cards = []
    for token in ("student-one", "student-two", "student-three"):
        qr = qrcode.QRCode(
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=8,
            border=4
        )
        qr.add_data(f"ROTQR:{token}")
        qr.make(fit=True)
        card = np.full((450, 440, 3), 255, dtype=np.uint8)
        qr_image = np.array(qr.make_image().convert("RGB").resize((280, 280)))
        card[130:410, 80:360] = cv2.cvtColor(qr_image, cv2.COLOR_RGB2BGR)
        cv2.circle(card, (220, 55), 18, (0, 0, 255), -1)
        cards.append(card)

    separator = np.full((450, 40, 3), 255, dtype=np.uint8)
    frame = np.hstack((cards[0], separator, cards[1], separator, cards[2]))
    results = MultiCardScanner().scan_frame(frame)

    assert {item["student_token"] for item in results} == {
        "student-one",
        "student-two",
        "student-three"
    }
    assert {item["answer"] for item in results} == {"A"}


def test_scanner_preserves_short_student_id_and_orientation_type():
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=8,
        border=4
    )
    qr.add_data("S042")
    qr.make(fit=True)
    card = np.full((450, 440, 3), 255, dtype=np.uint8)
    qr_image = np.array(qr.make_image().convert("RGB").resize((280, 280)))
    card[130:410, 80:360] = cv2.cvtColor(qr_image, cv2.COLOR_RGB2BGR)
    cv2.circle(card, (220, 55), 18, (0, 0, 255), -1)

    results = MultiCardScanner().scan_frame(card)

    assert len(results) == 1
    assert results[0]["student_token"] == "S042"
    assert results[0]["identifier_type"] == "student_id"
    assert results[0]["answer"] == "A"
