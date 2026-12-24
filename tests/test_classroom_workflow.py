import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import app as app_module
import auth_module
import database
import qr_generator
from services import report_service, response_processor


class ClassroomWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.output = self.root / "output"
        self.output.mkdir()
        self.patches = [
            patch("database.DATABASE_PATH", self.root / "test.db"),
            patch("app.OUTPUT_DIR", self.output),
            patch("services.report_service.OUTPUT_DIR", self.output),
            patch("qr_generator.OUTPUT_DIR", self.output),
            patch("qr_generator.QR_DIR", self.output / "qr_codes"),
            patch("qr_generator.CARD_DIR", self.output / "cards"),
            patch("qr_generator.MANIFEST_PATH", self.output / "qr_manifest.json"),
            patch("qr_generator.PDF_PATH", self.output / "student_qr_cards.pdf")
        ]
        for patcher in self.patches:
            patcher.start()
        database.init_db()
        self.original_scanner = app_module.scanner
        self.original_camera = app_module.camera
        self.original_active_question = app_module.active_question_id
        self.original_scanning = app_module.scanning
        app_module.scanner = None
        app_module.camera = None
        app_module.active_question_id = None
        app_module.scanning = False
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.scanner = self.original_scanner
        app_module.camera = self.original_camera
        app_module.active_question_id = self.original_active_question
        app_module.scanning = self.original_scanning
        for patcher in reversed(self.patches):
            patcher.stop()
        self.temporary_directory.cleanup()

    def create_class(self):
        response = self.client.post("/api/classes", json={
            "class_name": "Class 10",
            "section": "A",
            "academic_year": "2026-27"
        })
        self.assertEqual(response.status_code, 201)
        return response.json["class"]["id"]

    def add_student(self, class_id, code, name):
        response = self.client.post(
            f"/api/classes/{class_id}/students",
            json={"student_code": code, "student_name": name}
        )
        self.assertEqual(response.status_code, 201)
        return response.json["student"]

    def add_question(self, text, answer):
        response = self.client.post("/api/questions", json={
            "question_text": text,
            "option_a": "One",
            "option_b": "Two",
            "option_c": "Three",
            "option_d": "Four",
            "correct_answer": answer
        })
        self.assertEqual(response.status_code, 201)
        return response.json["question"]["id"]

    def create_test(self, class_id, title, question_ids):
        response = self.client.post("/api/tests", json={
            "class_id": class_id,
            "test_name": title,
            "question_ids": question_ids
        })
        self.assertEqual(response.status_code, 201)
        return response.json["test"]["id"]

    def test_class_roster_manual_import_search_and_duplicate_validation(self):
        class_id = self.create_class()
        self.add_student(class_id, "STU001", "Ada Lovelace")
        duplicate = self.client.post(
            f"/api/classes/{class_id}/students",
            json={"student_code": "stu001", "student_name": "Duplicate"}
        )
        self.assertEqual(duplicate.status_code, 409)

        imported = self.client.post(
            f"/api/classes/{class_id}/students/import",
            json={"students": [
                {"student_code": "STU002", "student_name": "Grace Hopper"},
                {"student_code": "STU003", "student_name": "Katherine Johnson"}
            ]}
        )
        self.assertEqual(imported.status_code, 201)
        self.assertEqual(imported.json["imported"], 2)

        students = self.client.get(
            f"/api/classes/{class_id}/students"
        )
        self.assertEqual(len(students.json), 3)
        classes = {
            classroom["id"]: classroom
            for classroom in self.client.get("/api/classes").json
        }
        self.assertEqual(classes[class_id]["student_count"], 3)

        invalid_import = self.client.post(
            f"/api/classes/{class_id}/students/import",
            json={"students": [
                {"student_code": "STU004", "student_name": "First"},
                {"student_code": "stu004", "student_name": "Duplicate"}
            ]}
        )
        self.assertEqual(invalid_import.status_code, 400)
        self.assertEqual(len(database.get_students(class_id)), 3)

        search = self.client.get(
            f"/api/classes/{class_id}/students?search=grace"
        )
        self.assertEqual([row["student_code"] for row in search.json], ["STU002"])

    def test_class_archive_restore_and_safe_delete(self):
        class_id = self.create_class()
        active_delete = self.client.delete(f"/api/classes/{class_id}")
        self.assertEqual(active_delete.status_code, 409)

        archived = self.client.post(
            f"/api/classes/{class_id}/archive",
            json={"archived": True}
        )
        self.assertEqual(archived.status_code, 200)
        self.assertEqual(self.client.get("/api/classes").json, [])
        archived_class = self.client.get(
            "/api/classes?include_archived=1"
        ).json[0]
        self.assertTrue(archived_class["is_archived"])

        restored = self.client.post(
            f"/api/classes/{class_id}/archive",
            json={"archived": False}
        )
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(
            self.client.delete(f"/api/classes/{class_id}").status_code,
            409
        )
        self.assertEqual(
            self.client.post(
                f"/api/classes/{class_id}/archive",
                json={"archived": True}
            ).status_code,
            200
        )
        self.assertEqual(
            self.client.delete(f"/api/classes/{class_id}").status_code,
            200
        )

    def test_sections_keep_independent_students_and_navigation_when_edited(self):
        section_a_id = self.create_class()
        section_b_response = self.client.post("/api/classes", json={
            "class_name": "Class 10",
            "section": "B",
            "academic_year": "2026-27"
        })
        self.assertEqual(section_b_response.status_code, 201)
        section_b_id = section_b_response.json["class"]["id"]
        self.add_student(section_a_id, "STU001", "Ada Lovelace")
        self.add_student(section_b_id, "STU001", "Grace Hopper")

        classes = {
            classroom["id"]: classroom
            for classroom in self.client.get("/api/classes").json
        }
        self.assertEqual(classes[section_a_id]["student_count"], 1)
        self.assertEqual(classes[section_b_id]["student_count"], 1)
        for class_id in (section_a_id, section_b_id):
            page = self.client.get(f"/classes/{class_id}/students")
            self.assertEqual(page.status_code, 200)
            self.assertIn(f'data-class-id="{class_id}"'.encode(), page.data)

        self.assertEqual(
            [student["student_name"] for student in self.client.get(
                f"/api/classes/{section_a_id}/students"
            ).json],
            ["Ada Lovelace"]
        )
        self.assertEqual(
            [student["student_name"] for student in self.client.get(
                f"/api/classes/{section_b_id}/students"
            ).json],
            ["Grace Hopper"]
        )

        edited = self.client.patch(f"/api/classes/{section_b_id}", json={
            "class_name": "Class 10",
            "section": "C",
            "academic_year": "2026-27"
        })
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json["class"]["id"], section_b_id)
        self.assertEqual(edited.json["class"]["section"], "C")
        self.assertEqual(
            self.client.get(f"/api/classes/{section_b_id}/students").json[0]["student_name"],
            "Grace Hopper"
        )

        duplicate = self.client.post("/api/classes", json={
            "class_name": "Class 10",
            "section": "A",
            "academic_year": "2026-27"
        })
        self.assertEqual(duplicate.status_code, 409)

    def test_next_regulation_is_calculated_and_created_once(self):
        created = self.client.post("/api/classes", json={
            "class_name": "Class 10",
            "section": "A",
            "academic_year": "2023-2024"
        })
        self.assertEqual(created.status_code, 201)

        regulations = self.client.get("/api/regulations")
        self.assertEqual(regulations.status_code, 200)
        self.assertEqual(regulations.json["latest"], "2023-2024")
        self.assertEqual(regulations.json["next"], "2024-2025")

        first = self.client.post("/api/regulations")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json["academic_year"], "2024-2025")

        next_regulation = self.client.post("/api/regulations")
        self.assertEqual(next_regulation.status_code, 201)
        self.assertEqual(next_regulation.json["academic_year"], "2025-2026")
        years = self.client.get("/api/regulations").json["years"]
        self.assertEqual(years.count("2024-2025"), 1)

    def test_archived_class_with_tests_cannot_be_permanently_deleted(self):
        class_id = self.create_class()
        question_id = self.add_question("Question?", "A")
        test_id = self.create_test(class_id, "Preserved test", [question_id])
        self.assertEqual(
            self.client.post(
                f"/api/classes/{class_id}/archive",
                json={"archived": True}
            ).status_code,
            200
        )

        deleted = self.client.delete(f"/api/classes/{class_id}")

        self.assertEqual(deleted.status_code, 409)
        self.assertTrue(database.get_class(class_id)["is_archived"])
        self.assertEqual(
            self.client.get(f"/api/tests?class_id={class_id}").json[0]["id"],
            test_id
        )

    def test_archived_class_tests_can_be_deleted_without_affecting_other_class(self):
        first_class_id = self.create_class()
        second_class = self.client.post("/api/classes", json={
            "class_name": "Class 9",
            "section": "B",
            "academic_year": "2026-27"
        }).json["class"]
        second_class_id = second_class["id"]
        first_student = self.add_student(first_class_id, "STU001", "Ada")
        second_student = self.add_student(second_class_id, "STU002", "Grace")

        exclusive_question_id = self.add_question("First-only?", "A")
        shared_question_id = self.add_question("Shared?", "B")
        remaining_question_id = self.add_question("Second-only?", "C")
        other_class_question_id = self.add_question("Other class?", "D")

        first_test_id = self.create_test(
            first_class_id,
            "First test",
            [exclusive_question_id, shared_question_id]
        )
        remaining_test_id = self.create_test(
            first_class_id,
            "Remaining test",
            [shared_question_id, remaining_question_id]
        )
        other_test_id = self.create_test(
            second_class_id,
            "Other class test",
            [shared_question_id, other_class_question_id]
        )

        for test_id, student, answer in (
            (first_test_id, first_student, "A"),
            (other_test_id, second_student, "B"),
            (remaining_test_id, first_student, "B")
        ):
            started = self.client.post(f"/api/tests/{test_id}/start")
            self.assertEqual(started.status_code, 200)
            self.assertEqual(
                response_processor.process_response(
                    student["student_token"],
                    answer
                )["status"],
                "recorded"
            )
            self.assertEqual(
                self.client.post(f"/api/tests/{test_id}/finish").status_code,
                200
            )

        for class_id in (first_class_id, second_class_id):
            cards = self.client.get(f"/classes/{class_id}/cards.pdf")
            self.assertEqual(cards.status_code, 200)
            cards.close()

        report_paths = {}
        for test_id in (first_test_id, remaining_test_id, other_test_id):
            report_paths[test_id] = (
                report_service.generate_pdf_report(test_id),
                report_service.generate_excel_report(test_id)
            )
            self.assertTrue(all(path.is_file() for path in report_paths[test_id]))

        active_delete = self.client.delete(f"/api/tests/{first_test_id}")
        self.assertEqual(active_delete.status_code, 409)
        active_bulk_delete = self.client.delete(
            f"/api/tests?class_id={first_class_id}"
        )
        self.assertEqual(active_bulk_delete.status_code, 409)
        self.assertEqual(len(database.get_tests(first_class_id)), 2)

        self.assertEqual(
            self.client.post(
                f"/api/classes/{first_class_id}/archive",
                json={"archived": True}
            ).status_code,
            200
        )
        archived_tests = self.client.get(
            f"/api/tests?class_id={first_class_id}"
        )
        self.assertEqual(len(archived_tests.json), 2)

        deleted_one = self.client.delete(f"/api/tests/{first_test_id}")
        self.assertEqual(deleted_one.status_code, 200)
        self.assertIsNone(database.get_test(first_test_id))
        self.assertIsNone(database.get_question_by_id(exclusive_question_id))
        self.assertIsNotNone(database.get_question_by_id(shared_question_id))
        self.assertIsNotNone(database.get_test(remaining_test_id))
        self.assertIsNotNone(database.get_test(other_test_id))
        self.assertFalse(any(path.exists() for path in report_paths[first_test_id]))
        self.assertTrue(all(path.is_file() for path in report_paths[remaining_test_id]))
        self.assertTrue(all(path.is_file() for path in report_paths[other_test_id]))
        with database.get_connection() as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM responses WHERE test_id = ?",
                (first_test_id,)
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM test_students WHERE test_id = ?",
                (first_test_id,)
            ).fetchone()[0], 0)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM responses WHERE test_id = ?",
                (other_test_id,)
            ).fetchone()[0], 1)

        deleted_remaining = self.client.delete(
            f"/api/tests?class_id={first_class_id}"
        )
        self.assertEqual(deleted_remaining.status_code, 200)
        self.assertEqual(deleted_remaining.json["deleted_count"], 1)
        self.assertIsNone(database.get_test(remaining_test_id))
        self.assertIsNone(
            database.get_question_by_id(remaining_question_id)
        )
        self.assertIsNotNone(database.get_question_by_id(shared_question_id))
        self.assertIsNotNone(database.get_test(other_test_id))
        self.assertFalse(any(
            path.exists() for path in report_paths[remaining_test_id]
        ))
        self.assertTrue(all(
            path.is_file() for path in report_paths[other_test_id]
        ))

        first_pdf = (
            self.output / "cards" /
            f"class_{first_class_id}_student_qr_cards.pdf"
        )
        second_pdf = (
            self.output / "cards" /
            f"class_{second_class_id}_student_qr_cards.pdf"
        )
        first_qr = (
            self.output / "qr_codes" /
            f"student_{first_student['id']:04d}.png"
        )
        second_qr = (
            self.output / "qr_codes" /
            f"student_{second_student['id']:04d}.png"
        )
        manifest_path = self.output / "qr_manifest.json"
        self.assertTrue(first_pdf.is_file())
        self.assertTrue(second_pdf.is_file())
        self.assertTrue(first_qr.is_file())
        self.assertTrue(second_qr.is_file())

        deleted_class = self.client.delete(f"/api/classes/{first_class_id}")
        self.assertEqual(deleted_class.status_code, 200)
        self.assertIsNone(database.get_class(first_class_id))
        self.assertFalse(first_pdf.exists())
        self.assertFalse(first_qr.exists())
        self.assertTrue(second_pdf.is_file())
        self.assertTrue(second_qr.is_file())
        self.assertTrue(all(
            path.is_file() for path in report_paths[other_test_id]
        ))
        remaining_manifest = json.loads(
            manifest_path.read_text(encoding="utf-8")
        )
        self.assertNotIn(first_student["student_token"], remaining_manifest)
        self.assertIn(second_student["student_token"], remaining_manifest)

        retained_student = database.get_student_by_id(first_student["id"])
        self.assertEqual(
            retained_student["student_token"],
            first_student["student_token"]
        )
        self.assertIsNone(retained_student["class_id"])
        self.assertIsNotNone(database.get_student_by_id(second_student["id"]))
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(
            cv2.imread(str(second_qr))
        )
        self.assertEqual(payload, f"S{second_student['id']:03d}")
        self.assertEqual(
            self.client.get(
                f"/api/tests/{other_test_id}/results"
            ).status_code,
            200
        )

        database.init_db()
        restarted_client = app_module.app.test_client()
        self.assertIsNone(database.get_class(first_class_id))
        self.assertIsNotNone(database.get_class(second_class_id))
        self.assertEqual(
            restarted_client.get(
                f"/api/tests?class_id={second_class_id}"
            ).json[0]["id"],
            other_test_id
        )
        self.assertTrue(second_qr.is_file())

    def test_class_delete_cleans_only_its_generated_files(self):
        first_class_id = self.create_class()
        second_class_response = self.client.post("/api/classes", json={
            "class_name": "Class 9",
            "section": "B",
            "academic_year": "2026-27"
        })
        self.assertEqual(second_class_response.status_code, 201)
        second_class_id = second_class_response.json["class"]["id"]
        first_student = self.add_student(first_class_id, "STU001", "Ada")
        second_student = self.add_student(second_class_id, "STU002", "Grace")

        for class_id in (first_class_id, second_class_id):
            response = self.client.get(f"/classes/{class_id}/cards.pdf")
            self.assertEqual(response.status_code, 200)
            response.close()
        custom_size_response = self.client.get(
            f"/classes/{first_class_id}/cards.pdf?size_cm=12"
        )
        self.assertEqual(custom_size_response.status_code, 200)
        custom_size_response.close()

        first_pdf = (
            self.output / "cards" /
            f"class_{first_class_id}_student_qr_cards.pdf"
        )
        first_custom_pdf = (
            self.output / "cards" /
            f"class_{first_class_id}_student_qr_cards_12cm.pdf"
        )
        second_pdf = (
            self.output / "cards" /
            f"class_{second_class_id}_student_qr_cards.pdf"
        )
        first_card = (
            self.output / "cards" /
            f"student_{first_student['id']:04d}.png"
        )
        second_card = (
            self.output / "cards" /
            f"student_{second_student['id']:04d}.png"
        )
        first_qr = (
            self.output / "qr_codes" /
            f"student_{first_student['id']:04d}.png"
        )
        second_qr = (
            self.output / "qr_codes" /
            f"student_{second_student['id']:04d}.png"
        )
        for path in (
            first_pdf, first_custom_pdf, second_pdf,
            first_card, second_card, first_qr, second_qr
        ):
            self.assertTrue(path.is_file())

        first_card_variant = (
            self.output / "cards" /
            f"student_{first_student['id']:04d}_legacy.png"
        )
        first_qr_variant = (
            self.output / "qr_codes" /
            f"student_{first_student['id']:04d}_legacy.png"
        )
        first_qr_backup = (
            self.output / "qr_codes" /
            f"student_{first_student['id']:04d}_legacy.png.bak"
        )
        first_card_variant.write_bytes(b"legacy card")
        first_qr_variant.write_bytes(b"legacy QR")
        first_qr_backup.write_bytes(b"legacy QR backup")
        first_class_backup = (
            self.output / "cards" /
            f"class_{first_class_id}_backup.pdf"
        )
        first_class_backup.write_bytes(b"class backup")
        first_card_class_dir = (
            self.output / "cards" / f"class_{first_class_id}"
        )
        first_qr_class_dir = (
            self.output / "qr_codes" / f"class_{first_class_id}"
        )
        first_output_class_dir = self.output / f"class_{first_class_id}"
        for directory in (
            first_card_class_dir,
            first_qr_class_dir,
            first_output_class_dir
        ):
            directory.mkdir()
            (directory / "legacy.png").write_bytes(b"legacy output")

        second_qr_class_dir = (
            self.output / "qr_codes" / f"class_{second_class_id}"
        )
        second_qr_class_dir.mkdir()
        second_class_qr = second_qr_class_dir / "student.png"
        second_class_qr.write_bytes(b"second class QR")
        first_output_backup = (
            self.output / f"class_{first_class_id}_backup.tmp"
        )
        first_output_backup.write_bytes(b"class backup")

        manifest_path = self.output / "qr_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest[first_student["student_token"]]["class_id"] = first_class_id
        manifest[second_student["student_token"]]["class_id"] = second_class_id
        manifest["shared-student-reference"] = {
            "student_id": first_student["id"],
            "class_id": second_class_id
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        report_path = self.output / "reports" / "keep.pdf"
        report_path.parent.mkdir(parents=True)
        report_path.write_bytes(b"unrelated report")

        active_delete = self.client.delete(f"/api/classes/{first_class_id}")
        self.assertEqual(active_delete.status_code, 409)
        self.assertTrue(first_pdf.is_file())

        archived = self.client.post(
            f"/api/classes/{first_class_id}/archive",
            json={"archived": True}
        )
        self.assertEqual(archived.status_code, 200)
        archived_classes = self.client.get(
            "/api/classes?include_archived=1"
        ).json
        self.assertTrue(next(
            item for item in archived_classes
            if item["id"] == first_class_id
        )["is_archived"])

        restored = self.client.post(
            f"/api/classes/{first_class_id}/archive",
            json={"archived": False}
        )
        self.assertEqual(restored.status_code, 200)
        self.assertTrue(first_pdf.is_file())
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(
            cv2.imread(str(first_qr))
        )
        self.assertEqual(payload, f"S{first_student['id']:03d}")
        rearchived = self.client.post(
            f"/api/classes/{first_class_id}/archive",
            json={"archived": True}
        )
        self.assertEqual(rearchived.status_code, 200)

        deleted = self.client.delete(f"/api/classes/{first_class_id}")

        self.assertEqual(deleted.status_code, 200)
        self.assertIsNone(database.get_class(first_class_id))
        self.assertIsNotNone(database.get_class(second_class_id))
        for path in (
            first_pdf,
            first_custom_pdf,
            first_card,
            first_qr,
            first_card_variant,
            first_qr_variant,
            first_qr_backup,
            first_class_backup,
            first_card_class_dir,
            first_qr_class_dir,
            first_output_class_dir,
            first_output_backup
        ):
            self.assertFalse(path.exists())
        for path in (
            second_pdf,
            second_card,
            second_qr,
            report_path
        ):
            self.assertTrue(path.is_file())
        self.assertTrue(second_qr_class_dir.is_dir())
        self.assertTrue(second_class_qr.is_file())
        remaining_manifest = json.loads(
            manifest_path.read_text(encoding="utf-8")
        )
        self.assertNotIn(first_student["student_token"], remaining_manifest)
        self.assertIn(second_student["student_token"], remaining_manifest)
        self.assertIn("shared-student-reference", remaining_manifest)

        retained_student = database.get_student_by_id(first_student["id"])
        self.assertIsNotNone(retained_student)
        self.assertIsNone(retained_student["class_id"])
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(
            cv2.imread(str(second_qr))
        )
        self.assertEqual(payload, f"S{second_student['id']:03d}")
        second_class_cards = self.client.get(
            f"/classes/{second_class_id}/cards.pdf"
        )
        self.assertEqual(second_class_cards.status_code, 200)
        second_class_cards.close()

    def test_class_cleanup_preserves_shared_student_files(self):
        qr_generator.QRGenerator()
        exclusive_student_id = 50
        shared_student_id = 51
        class_pdf = (
            self.output / "cards" /
            "class_4_student_qr_cards_12cm.pdf"
        )
        class_pdf.write_bytes(b"class PDF")

        for student_id in (exclusive_student_id, shared_student_id):
            (self.output / "cards" / f"student_{student_id:04d}.png").write_bytes(
                b"card"
            )
            (self.output / "qr_codes" / f"student_{student_id:04d}.png").write_bytes(
                b"QR"
            )

        cleanup_plan = qr_generator.QRGenerator.get_class_cleanup_plan(
            4,
            [exclusive_student_id, shared_student_id],
            [shared_student_id]
        )
        qr_generator.QRGenerator.cleanup_class_generated_files(
            4,
            cleanup_plan
        )

        self.assertFalse(class_pdf.exists())
        self.assertFalse(
            (self.output / "cards" / "student_0050.png").exists()
        )
        self.assertFalse(
            (self.output / "qr_codes" / "student_0050.png").exists()
        )
        self.assertTrue(
            (self.output / "cards" / "student_0051.png").is_file()
        )
        self.assertTrue(
            (self.output / "qr_codes" / "student_0051.png").is_file()
        )

    def test_teacher_controlled_test_scoring_and_repeat_question(self):
        class_id = self.create_class()
        first = self.add_student(class_id, "STU001", "Ada")
        second = self.add_student(class_id, "STU002", "Grace")
        other_class = self.client.post("/api/classes", json={
            "class_name": "Class 9",
            "section": "B",
            "academic_year": "2026-27"
        }).json["class"]["id"]
        outsider = self.add_student(other_class, "STU099", "Outside student")
        q1 = self.add_question("Question one?", "A")
        q2 = self.add_question("Question two?", "B")
        test_id = self.create_test(class_id, "Unit test", [q1, q2])
        details = self.client.get(f"/api/tests/{test_id}")
        self.assertEqual(
            [question["id"] for question in details.json["test"]["questions"]],
            [q1, q2]
        )

        started = self.client.post(f"/api/tests/{test_id}/start")
        self.assertEqual(started.status_code, 200)
        self.assertEqual(
            response_processor.process_response(outsider["student_token"], "A")["status"],
            "wrong_class"
        )
        self.assertEqual(
            self.client.get("/api/active-question").json["question"]["id"],
            q1
        )
        self.assertEqual(
            response_processor.process_response(first["student_token"], "A")["status"],
            "recorded"
        )
        self.assertEqual(
            response_processor.process_response(first["student_token"], "A")["status"],
            "duplicate"
        )
        self.assertEqual(
            response_processor.process_response(second["student_token"], "D")["status"],
            "recorded"
        )

        advanced = self.client.post(f"/api/tests/{test_id}/next")
        self.assertEqual(advanced.status_code, 200)
        self.assertEqual(advanced.json["test"]["question"]["id"], q2)
        self.assertEqual(
            response_processor.process_response(first["student_token"], "B")["status"],
            "recorded"
        )
        self.assertEqual(
            self.client.post(f"/api/tests/{test_id}/next").status_code,
            409
        )

        finished = self.client.post(f"/api/tests/{test_id}/finish")
        self.assertEqual(finished.status_code, 200)
        report = finished.json["report"]
        self.assertEqual(report["summary"]["total_students"], 2)
        self.assertEqual(report["summary"]["total_correct"], 2)
        self.assertEqual(report["summary"]["total_wrong"], 1)
        self.assertEqual(report["summary"]["total_unanswered"], 1)
        self.assertEqual(report["summary"]["class_accuracy"], 50.0)
        self.assertEqual(report["students"][0]["score"], "2/2")

        repeat_test = self.create_test(class_id, "Repeat", [q1])
        self.assertEqual(self.client.post(f"/api/tests/{repeat_test}/start").status_code, 200)
        self.assertEqual(
            response_processor.process_response(first["student_token"], "A")["status"],
            "recorded"
        )

    def test_class_qr_pdf_is_class_scoped_and_report_exports_download(self):
        class_id = self.create_class()
        student = self.add_student(class_id, "STU001", "Ada Lovelace")
        cards = self.client.get(f"/classes/{class_id}/cards.pdf")
        self.assertEqual(cards.status_code, 200)
        self.assertTrue(cards.data.startswith(b"%PDF"))
        cards.close()
        qr_path = self.output / "qr_codes" / f"student_{student['id']:04d}.png"
        qr_image = cv2.imread(str(qr_path))
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(qr_image)
        self.assertEqual(payload, f"S{student['id']:03d}")
        original_mtime = qr_path.stat().st_mtime_ns
        again = self.client.get(f"/classes/{class_id}/cards.pdf")
        self.assertEqual(again.status_code, 200)
        again.close()
        self.assertEqual(qr_path.stat().st_mtime_ns, original_mtime)

        question_id = self.add_question("Capital?", "A")
        test_id = self.create_test(class_id, "Export test", [question_id])
        self.assertEqual(self.client.post(f"/api/tests/{test_id}/start").status_code, 200)
        response_processor.process_response(
            f"S{student['id']:03d}",
            "A",
            identifier_type="student_id"
        )
        self.assertEqual(self.client.post(f"/api/tests/{test_id}/finish").status_code, 200)

        pdf = self.client.get(f"/reports/{test_id}.pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.mimetype, "application/pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        pdf.close()

        excel = self.client.get(f"/reports/{test_id}.xlsx")
        self.assertEqual(excel.status_code, 200)
        self.assertIn("spreadsheetml", excel.mimetype)
        self.assertTrue(excel.data.startswith(b"PK"))
        excel.close()

    def test_unassigned_draft_question_management_and_assignment(self):
        class_id = self.create_class()
        shared_question_id = self.add_question("Shared question?", "A")
        auth_module.init_auth()
        with database.get_connection() as connection:
            teacher_id = connection.execute("""
                INSERT INTO users (
                    username, password_hash, role, full_name,
                    must_change_password
                ) VALUES ('workflow_teacher', 'unused', 'teacher',
                          'Workflow Teacher', 0)
            """).lastrowid
            connection.execute("""
                INSERT INTO teacher_class_assignments (teacher_id, class_id)
                VALUES (?, ?)
            """, (teacher_id, class_id))
        with self.client.session_transaction() as session:
            session["user_id"] = teacher_id
            session["csrf_token"] = "workflow-csrf"
        headers = {"X-CSRFToken": "workflow-csrf"}

        created = self.client.post(
            "/api/test-drafts",
            json={"test_name": "Draft"},
            headers=headers
        )
        self.assertEqual(created.status_code, 201)
        test = created.json["test"]
        draft_id = test["id"]
        self.assertEqual(test["kind"], "draft")
        self.assertIsNone(test["class_id"])
        self.assertEqual(test["questions"], [])
        empty_assignment = self.client.post(
            f"/api/test-drafts/{draft_id}/assign",
            json={"class_id": class_id},
            headers=headers
        )
        self.assertEqual(empty_assignment.status_code, 400)

        updated_name = self.client.patch(
            f"/api/test-drafts/{draft_id}",
            json={"test_name": "Draft review"},
            headers=headers
        )
        self.assertEqual(updated_name.status_code, 200)

        manual = self.client.post(
            f"/api/test-drafts/{draft_id}/questions",
            json={"question": {
                "question_text": "Manual question?",
                "option_a": "One",
                "option_b": "Two",
                "option_c": "Three",
                "option_d": "Four",
                "correct_answer": "B"
            }},
            headers=headers
        )
        self.assertEqual(manual.status_code, 201)
        self.assertEqual(manual.json["test"]["questions"][0]["source"], "manual")

        shared = self.client.post(
            f"/api/test-drafts/{draft_id}/questions",
            json={"question_ids": [shared_question_id, shared_question_id]},
            headers=headers
        )
        self.assertEqual(shared.status_code, 201)
        self.assertEqual(shared.json["added_count"], 1)
        repeated = self.client.post(
            f"/api/test-drafts/{draft_id}/questions",
            json={"question_ids": [shared_question_id]},
            headers=headers
        )
        self.assertEqual(repeated.status_code, 201)
        self.assertEqual(repeated.json["added_count"], 0)

        edited = self.client.patch(
            f"/api/test-drafts/{draft_id}/questions/{shared_question_id}",
            json={
                "question_text": "Edited test copy?",
                "option_a": "One",
                "option_b": "Two",
                "option_c": "Three",
                "option_d": "Four",
                "correct_answer": "C"
            },
            headers=headers
        )
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(
            database.get_question_by_id(shared_question_id)["question_text"],
            "Shared question?"
        )
        edited_question = next(
            question for question in edited.json["test"]["questions"]
            if question["source"].startswith("edited_copy:")
        )
        self.assertEqual(edited_question["question_text"], "Edited test copy?")

        imported = self.client.post(
            f"/api/test-drafts/{draft_id}/questions/import",
            json={"questions": [{
                "title": "Imported question?",
                "option_a": "One",
                "option_b": "Two",
                "option_c": "Three",
                "option_d": "Four",
                "correct": "D"
            }]},
            headers=headers
        )
        self.assertEqual(imported.status_code, 201)
        self.assertEqual(imported.json["imported"], 1)
        draft = database.get_test_draft(draft_id)
        self.assertIn("imported", {question["source"] for question in draft["questions"]})

        assigned = self.client.post(
            f"/api/test-drafts/{draft_id}/assign",
            json={"class_id": class_id},
            headers=headers
        )
        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(assigned.json["test"]["class_id"], class_id)
        test_id = assigned.json["test"]["id"]
        self.assertIsNone(database.get_test_draft(draft_id))
        self.assertEqual(len(database.get_test(test_id)["questions"]), 3)
        locked = self.client.post(f"/api/tests/{test_id}/questions", json={
            "question": {
                "question_text": "Too late?",
                "option_a": "One",
                "option_b": "Two",
                "option_c": "Three",
                "option_d": "Four",
                "correct_answer": "A"
            }
        })
        self.assertEqual(locked.status_code, 404)

        disposable_draft = self.client.post(
            "/api/test-drafts",
            json={"test_name": "Disposable draft"},
            headers=headers
        ).json["test"]
        deleted = self.client.delete(
            f"/api/test-drafts/{disposable_draft['id']}",
            headers=headers
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertIsNone(database.get_test_draft(disposable_draft["id"]))

    def test_legacy_test_schema_migration_preserves_associations(self):
        legacy_path = self.root / "legacy.db"
        with sqlite3.connect(legacy_path) as connection:
            connection.executescript("""
                CREATE TABLE classes (
                    id INTEGER PRIMARY KEY,
                    class_name TEXT NOT NULL,
                    section TEXT NOT NULL,
                    academic_year TEXT NOT NULL,
                    is_archived INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE questions (
                    id INTEGER PRIMARY KEY,
                    question_text TEXT NOT NULL,
                    option_a TEXT NOT NULL,
                    option_b TEXT NOT NULL,
                    option_c TEXT NOT NULL,
                    option_d TEXT NOT NULL,
                    correct_answer TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE tests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    class_id INTEGER NOT NULL REFERENCES classes(id)
                        ON DELETE RESTRICT,
                    test_name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'in_progress', 'completed')),
                    current_position INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    started_at TIMESTAMP,
                    completed_at TIMESTAMP,
                    created_by INTEGER
                );
                CREATE TABLE test_questions (
                    test_id INTEGER NOT NULL REFERENCES tests(id)
                        ON DELETE CASCADE,
                    question_id INTEGER NOT NULL REFERENCES questions(id)
                        ON DELETE RESTRICT,
                    position INTEGER NOT NULL,
                    PRIMARY KEY (test_id, question_id),
                    UNIQUE (test_id, position)
                );
                INSERT INTO classes (id, class_name, section, academic_year)
                VALUES (9, 'Class 9', 'A', '2026-27');
                INSERT INTO questions (
                    id, question_text, option_a, option_b, option_c, option_d,
                    correct_answer
                ) VALUES (14, 'Retained question?', 'A', 'B', 'C', 'D', 'A');
                INSERT INTO tests (id, class_id, test_name, created_by)
                VALUES (25, 9, 'Retained test', 3);
                INSERT INTO test_questions (test_id, question_id, position)
                VALUES (25, 14, 1);
            """)
        connection.close()

        with patch("database.DATABASE_PATH", legacy_path):
            database.init_db()
            with database.get_connection() as connection:
                test = connection.execute("""
                    SELECT id, class_id, test_name, created_by
                    FROM tests WHERE id = 25
                """).fetchone()
                association = connection.execute("""
                    SELECT question_id, position, source
                    FROM test_questions WHERE test_id = 25
                """).fetchone()
                class_column = next(
                    row for row in connection.execute("PRAGMA table_info(tests)")
                    if row["name"] == "class_id"
                )
                foreign_key_errors = connection.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall()
            self.assertEqual(dict(test), {
                "id": 25,
                "class_id": 9,
                "test_name": "Retained test",
                "created_by": 3
            })
            self.assertEqual(dict(association), {
                "question_id": 14,
                "position": 1,
                "source": "shared"
            })
            self.assertEqual(class_column["notnull"], 1)
            self.assertEqual(foreign_key_errors, [])


if __name__ == "__main__":
    unittest.main()
