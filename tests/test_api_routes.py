import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

import app as app_module
import database


class ApiRouteTests(unittest.TestCase):

    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path_patch = patch(
            "database.DATABASE_PATH",
            Path(self.temporary_directory.name) / "test.db"
        )
        self.database_path_patch.start()
        database.init_db()

        self.original_scanner = app_module.scanner
        self.original_camera = app_module.camera
        self.original_active_question_id = app_module.active_question_id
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
        app_module.active_question_id = self.original_active_question_id
        app_module.scanning = self.original_scanning
        self.database_path_patch.stop()
        self.temporary_directory.cleanup()

    def create_question(self):
        return self.client.post("/api/questions", json={
            "question_text": "What is 2 + 2?",
            "option_a": "3",
            "option_b": "4",
            "option_c": "5",
            "option_d": "6",
            "correct_answer": "B"
        })

    def test_student_registration_uses_existing_schema(self):
        response = self.client.post("/api/students", json={
            "student_name": "Student One",
            "student_token": "student-token-1"
        })

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json["student"]["student_token"],
            "student-token-1"
        )

        students = self.client.get("/api/students")
        self.assertEqual(students.status_code, 200)
        self.assertEqual(students.json[0]["student_name"], "Student One")

    def test_question_create_activate_and_results(self):
        created = self.create_question()
        self.assertEqual(created.status_code, 201)

        question_id = created.json["question"]["id"]
        questions = self.client.get("/api/questions")
        self.assertEqual(questions.status_code, 200)
        self.assertEqual(questions.json[0]["question_text"], "What is 2 + 2?")

        activated = self.client.post(
            "/api/questions/activate",
            json={"question_id": question_id}
        )
        self.assertEqual(activated.status_code, 200)

        active_question = self.client.get("/api/active-question")
        self.assertEqual(
            active_question.json["question"]["id"],
            question_id
        )

        results = self.client.get(
            "/api/results",
            query_string={"question_id": question_id}
        )
        self.assertEqual(results.status_code, 200)
        self.assertEqual(results.json["question"]["id"], question_id)
        self.assertEqual(results.json["summary"]["total_students"], 0)

    def test_results_without_active_question_return_json_not_bad_request(self):
        response = self.client.get("/api/results")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json["question"])
        self.assertEqual(response.json["students"], [])

    def test_import_route_accepts_existing_import_payload(self):
        response = self.client.post("/api/questions/import", json={
            "questions": [{
                "title": "Imported question",
                "option_a": "A",
                "option_b": "B",
                "option_c": "C",
                "option_d": "D",
                "correct": "A"
            }]
        })

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json["ok"])
        self.assertEqual(response.json["imported"], 1)

    def test_scan_frame_uses_existing_scanner_and_response_processor(self):
        self.create_question()
        app_module.question_service.activate_question(1)

        scanner = Mock()
        detections = [{"student_token": "student-token-1", "answer": "A"}]
        scanner.scan_frame.return_value = detections
        app_module.scanner = scanner

        processed = [{
            "success": True,
            "status": "recorded",
            "student_name": "Student One",
            "answer": "A",
            "is_correct": False
        }]

        image = np.zeros((8, 8, 3), dtype=np.uint8)
        encoded, buffer = cv2.imencode(".jpg", image)
        self.assertTrue(encoded)

        with patch(
            "app.response_processor.process_multiple_responses",
            return_value=processed
        ) as process_responses:
            response = self.client.post(
                "/api/scan-frame",
                data={"frame": (BytesIO(buffer.tobytes()), "frame.jpg")},
                content_type="multipart/form-data"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "ok")
        self.assertEqual(response.json["results"], processed)
        self.assertIsInstance(response.json["processing_ms"], (int, float))
        scanner.scan_frame.assert_called_once()
        process_responses.assert_called_once_with(detections)

    def test_scan_frame_rejects_missing_image_with_json(self):
        response = self.client.post("/api/scan-frame")

        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json)


if __name__ == "__main__":
    unittest.main()
