"""Generate ArUco student cards and two-up A4 landscape PDFs.

Marker ID is stable: database student ID N maps to ArUco ID N-1.
The marker itself provides both identity and orientation; no red dot is used.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from pathlib import Path

import cv2
from PIL import Image

from config import OUTPUT_DIR, QR_FOLDER, CARD_FOLDER, ARUCO_DICTIONARY

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = Path(OUTPUT_DIR)
QR_DIR = Path(QR_FOLDER)  # retained folder name for backward compatibility
CARD_DIR = Path(CARD_FOLDER)
MANIFEST_PATH = OUTPUT_DIR / "aruco_manifest.json"
PDF_PATH = OUTPUT_DIR / "student_aruco_cards.pdf"
SYSTEM_NAME = "QURIO_ARUCO"
PDF_DPI = 300
MARKER_CM = 13.1
MAX_MARKER_ID = 999
logger = logging.getLogger(__name__)
ARUCO_DICT = cv2.aruco.getPredefinedDictionary(ARUCO_DICTIONARY)


def format_student_marker_id(student_id: int) -> int:
    student_id = int(student_id)
    if student_id <= 0 or student_id > MAX_MARKER_ID + 1:
        raise ValueError("ArUco supports student database IDs 1 through 1000 with this dictionary.")
    return student_id - 1


class QRGenerator:
    """Legacy class name retained so existing app.py imports keep working."""

    def __init__(self):
        for directory in (OUTPUT_DIR, QR_DIR, CARD_DIR):
            directory.mkdir(parents=True, exist_ok=True)

    def generate_aruco(self, student_id, pixels=1400):
        marker_id = format_student_marker_id(student_id)
        image = cv2.aruco.generateImageMarker(ARUCO_DICT, marker_id, pixels, borderBits=1)
        path = QR_DIR / f"student_{int(student_id):04d}_aruco.png"
        Image.fromarray(image).convert("RGB").save(path, dpi=(PDF_DPI, PDF_DPI))
        return Image.open(path).convert("RGB"), path

    # Compatibility method for old callers; returned image is now ArUco.
    def generate_qr(self, student_token, student_id, size=1400):
        return self.generate_aruco(student_id, pixels=size)

    @staticmethod
    def _normalize_students(students):
        if not isinstance(students, (list, tuple)) or not students:
            raise ValueError("At least one registered student is required.")
        normalized, seen = [], set()
        for student in students:
            sid = int(student["id"])
            marker_id = format_student_marker_id(sid)
            if sid in seen:
                raise ValueError(f"Duplicate student ID: {sid}")
            seen.add(sid)
            normalized.append({
                "id": sid,
                "marker_id": marker_id,
                "student_name": str(student.get("student_name") or student.get("name") or "Student"),
                "student_code": str(student.get("student_code") or f"S{sid:03d}"),
                "student_token": str(student.get("student_token") or student.get("qr_token") or ""),
                "class_id": student.get("class_id"),
            })
        return sorted(normalized, key=lambda x: x["id"])

    def generate_cards(self, students, card_size_cm=None):
        students = self._normalize_students(students)
        manifest = {}
        try:
            if MANIFEST_PATH.exists():
                old = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
                if isinstance(old, dict):
                    manifest = old
        except (OSError, ValueError):
            logger.warning("Could not read previous ArUco manifest; creating a fresh one.")

        results = []
        for number, student in enumerate(students, 1):
            marker = cv2.aruco.generateImageMarker(
                ARUCO_DICT, student["marker_id"], 1400, borderBits=1
            )
            marker_path = QR_DIR / f"student_{student['id']:04d}_aruco.png"
            Image.fromarray(marker).convert("RGB").save(marker_path, dpi=(PDF_DPI, PDF_DPI))
            card_path = CARD_DIR / f"student_{student['id']:04d}_aruco.png"
            Image.fromarray(marker).convert("RGB").save(card_path, dpi=(PDF_DPI, PDF_DPI))
            result = {
                "card_number": number,
                "student_id": student["id"],
                "marker_id": student["marker_id"],
                "student_qr_id": f"S{student['id']:03d}",
                "student_name": student["student_name"],
                "student_code": student["student_code"],
                "student_token": student["student_token"],
                "qr_path": str(marker_path),
                "card_path": str(card_path),
            }
            results.append(result)
            manifest[str(student["marker_id"])] = {
                "student_id": student["id"],
                "student_name": student["student_name"],
                "student_code": student["student_code"],
                "class_id": student["class_id"],
                "dictionary": "DICT_5X5_1000",
                "system": SYSTEM_NAME,
            }
        MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return results

    def generate_pdf(self, students, pdf_path=None, size_cm=None):
        # Keep physical marker size fixed at 13.1 cm as requested.
        if size_cm is not None and abs(float(size_cm) - MARKER_CM) > 0.01:
            logger.warning("Requested size_cm=%s ignored; ArUco marker is fixed at %.1f cm.", size_cm, MARKER_CM)
        cards = self.generate_cards(students)
        target = Path(pdf_path) if pdf_path else PDF_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        self._write_pdf(cards, target)
        return target

    @staticmethod
    def _write_pdf(cards, target_path):
        """Write the two-card + orientation-guide layout shown in the reference."""
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import cm
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        page_w, page_h = landscape(A4)
        half_w = page_w / 2
        marker_side = MARKER_CM * cm
        pdf = canvas.Canvas(str(target_path), pagesize=(page_w, page_h))

        for start in range(0, len(cards), 2):
            pair = cards[start:start + 2]

            # PAGE 1: two bordered student cards, each with one large ArUco marker.
            # No red dot, no A/B/C/D labels, and no extra orientation marker.
            for slot, card in enumerate(pair):
                x0 = slot * half_w
                cx = x0 + half_w / 2
                cy = page_h / 2

                pdf.setStrokeColorRGB(0.82, 0.82, 0.84)
                pdf.setLineWidth(0.65)
                pdf.roundRect(
                    x0 + 0.25 * cm,
                    0.25 * cm,
                    half_w - 0.50 * cm,
                    page_h - 0.50 * cm,
                    0.28 * cm,
                    stroke=1,
                    fill=0,
                )

                marker_x = cx - marker_side / 2
                marker_y = cy - marker_side / 2
                with Image.open(card["card_path"]) as im:
                    pdf.drawImage(
                        ImageReader(im.convert("RGB")),
                        marker_x,
                        marker_y,
                        width=marker_side,
                        height=marker_side,
                        preserveAspectRatio=True,
                        mask="auto",
                    )

                pdf.setFillColorRGB(0.05, 0.05, 0.05)
                pdf.setFont("Helvetica-Bold", 8.5)
                pdf.drawCentredString(cx, 0.95 * cm, card["student_name"][:34])
                pdf.setFont("Helvetica", 7)
                pdf.drawCentredString(cx, 0.52 * cm, f"Student ID: {card['student_code']}")

            pdf.showPage()

            # PAGE 2: orientation-only reference page. No marker or red dot.
            mid_y = page_h / 2
            top_y = page_h - 1.05 * cm
            bottom_y = 1.05 * cm
            pdf.setFillColorRGB(0.05, 0.05, 0.05)
            pdf.setFont("Helvetica-Bold", 9)

            if len(pair) == 2:
                # Two mirrored answer guides, with B/D beside the central seam.
                for cx in (page_w * 0.25, page_w * 0.75):
                    pdf.drawCentredString(cx, top_y, "A")
                    pdf.drawCentredString(cx, bottom_y, "C")
                pdf.drawCentredString(0.70 * cm, mid_y, "B")
                pdf.drawCentredString(half_w - 0.45 * cm, mid_y, "D")
                pdf.drawCentredString(half_w + 0.45 * cm, mid_y, "B")
                pdf.drawCentredString(page_w - 0.70 * cm, mid_y, "D")
            else:
                # One student is printed in the LEFT card slot on the
                # preceding page. Put that student's orientation guide on
                # the OPPOSITE (RIGHT) half of this page, using the exact
                # same scale and edge positions as the right-hand guide
                # in the two-student layout.
                cx = page_w * 0.75
                pdf.setFont("Helvetica-Bold", 20)
                pdf.drawCentredString(cx, top_y, "A")
                pdf.drawCentredString(half_w + 0.45 * cm, mid_y, "B")
                pdf.drawCentredString(page_w - 0.70 * cm, mid_y, "D")
                pdf.drawCentredString(cx, bottom_y, "C")

            pdf.showPage()

        pdf.save()

    @staticmethod
    def get_class_cleanup_plan(class_id, student_ids, shared_student_ids=()):
        class_id = int(class_id)
        shared = {int(x) for x in shared_student_ids}
        exclusive = {int(x) for x in student_ids} - shared
        paths = set()
        for directory in (OUTPUT_DIR, CARD_DIR, QR_DIR):
            paths.update(directory.glob(f"class_{class_id}_*"))
            paths.update(directory.glob(f".class_{class_id}_*"))
        for directory in (CARD_DIR, QR_DIR):
            paths.add(directory / f"class_{class_id}")
        paths.add(OUTPUT_DIR / f"class_{class_id}")
        for sid in exclusive:
            for directory in (CARD_DIR, QR_DIR):
                paths.add(directory / f"student_{sid:04d}_aruco.png")
                paths.add(directory / f"student_{sid:04d}_aruco.png.*")
                paths.add(directory / f"student_{sid:04d}.png")
        return {"student_ids": exclusive, "paths": sorted(paths, key=str)}

    @staticmethod
    def cleanup_class_generated_files(class_id, cleanup_plan):
        for path in cleanup_plan["paths"]:
            try:
                if path.is_symlink() or path.is_file():
                    path.unlink()
                elif path.is_dir():
                    shutil.rmtree(path)
            except FileNotFoundError:
                pass
        QRGenerator._remove_class_manifest_entries(class_id, cleanup_plan["student_ids"])

    @staticmethod
    def _remove_class_manifest_entries(class_id, student_ids):
        try:
            manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        ids = {int(x) for x in student_ids}
        retained = {key: value for key, value in manifest.items()
                    if not isinstance(value, dict) or int(value.get("student_id", -1)) not in ids}
        if retained != manifest:
            temp = None
            try:
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=MANIFEST_PATH.parent,
                                                 prefix="aruco_manifest.", suffix=".tmp", delete=False) as f:
                    temp = Path(f.name)
                    json.dump(retained, f, indent=2)
                os.replace(temp, MANIFEST_PATH)
            finally:
                if temp and temp.exists():
                    temp.unlink()


if __name__ == "__main__":
    import database
    database.init_db()
    students = database.get_students()
    if not students:
        print("No registered students found.")
    else:
        output = QRGenerator().generate_pdf(students)
        print(f"Generated ArUco cards for {len(students)} students: {output}")
