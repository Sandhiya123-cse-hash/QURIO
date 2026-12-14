import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
from PIL import Image

import qr_generator


class QRGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [
            patch("qr_generator.OUTPUT_DIR", root / "output"),
            patch("qr_generator.QR_DIR", root / "output" / "qr_codes"),
            patch("qr_generator.CARD_DIR", root / "output" / "cards"),
            patch("qr_generator.MANIFEST_PATH", root / "output" / "qr_manifest.json"),
            patch("qr_generator.PDF_PATH", root / "output" / "student_qr_cards.pdf"),
        ]
        for item in self.patches:
            item.start()
        self.students = [
            {"id": 1, "student_name": "Ada Lovelace", "student_token": "legacy-ada-token", "qr_token": "ABC12345", "student_code": "ST001"},
            {"id": 2, "student_name": "Alan Turing", "student_token": "legacy-alan-token", "qr_token": "XYZ67890", "student_code": "ST002"},
        ]

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_qr_contains_stable_student_token_and_marker(self):
        generator = qr_generator.QRGenerator()
        generator.generate_cards([self.students[0]])
        qr_path = qr_generator.QR_DIR / "student_0001.png"
        card_path = qr_generator.CARD_DIR / "student_0001.png"
        self.assertTrue(qr_path.is_file())
        self.assertTrue(card_path.is_file())

        qr_image = cv2.imread(str(qr_path))
        qr_image = cv2.resize(qr_image, (1323, 1323), interpolation=cv2.INTER_NEAREST)
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(qr_image)
        self.assertEqual(payload, "ROTQR:ABC12345")
        compact = qr_generator.qrcode.QRCode(
            version=1,
            error_correction=qr_generator.qrcode.constants.ERROR_CORRECT_M,
            box_size=16,
            border=4,
        )
        compact.add_data("ROTQR:ABC12345", optimize=0)
        compact.make(fit=False)
        self.assertEqual(compact.version, 1)
        self.assertEqual(len(compact.get_matrix()), 29)  # 21 modules + 4-module quiet zone each side

        with Image.open(card_path) as card:
            expected_side = round(
                qr_generator.CARD_SIZE_CM / 2.54 * qr_generator.PDF_DPI
            )
            self.assertEqual(card.size, (expected_side, expected_side))
            scale = card.width / qr_generator.CARD_WIDTH
            marker_size = round(qr_generator.ORIENTATION_MARKER_SIZE * scale)
            marker_x = (card.width - marker_size) // 2
            marker_y = (
                round(qr_generator.CARD_QR_TOP * scale)
                - marker_size
                - round(qr_generator.ORIENTATION_MARKER_GAP * scale)
            )
            self.assertEqual(
                card.getpixel((marker_x + marker_size // 2, marker_y + marker_size // 2)),
                (255, 0, 0),
            )

    def test_pdf_uses_two_cards_per_a4_landscape_page_and_reference_qr_size(self):
        generator = qr_generator.QRGenerator()
        pdf_path = generator.generate_pdf(
            self.students,
            pdf_path=Path(self.temp.name) / "cards.pdf",
        )
        data = pdf_path.read_bytes()
        self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", data)), 1)
        media_box = re.search(
            rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]",
            data,
        )
        self.assertIsNotNone(media_box)
        width, height = map(float, media_box.groups())
        self.assertAlmostEqual(width, 29.7 / 2.54 * 72, places=2)
        self.assertAlmostEqual(height, 21 / 2.54 * 72, places=2)
        self.assertAlmostEqual(qr_generator.TARGET_QR_SIZE_CM, 15.5, places=2)



if __name__ == "__main__":
    unittest.main()
