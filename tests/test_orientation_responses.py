import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database


class OrientationResponseTests(unittest.TestCase):
    def test_repeated_orientations_keep_latest_current_response(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch(
                "database.DATABASE_PATH",
                Path(directory) / "orientation.db"
            ):
                database.init_db()
                with database.get_connection() as connection:
                    connection.execute(
                        "INSERT INTO students(student_name, student_token, qr_token) "
                        "VALUES (?, ?, ?)",
                        ("Student One", "token-one", "qr-one")
                    )
                    connection.execute(
                        "INSERT INTO questions("
                        "question_text, option_a, option_b, option_c, option_d,"
                        " correct_answer, is_active"
                        ") VALUES (?, ?, ?, ?, ?, ?, 1)",
                        ("Question", "A", "B", "C", "D", "A")
                    )

                student = database.get_student_by_token("token-one")
                question = database.get_active_question()

                for answer in ("A", "B", "A", "C", "D", "C"):
                    self.assertTrue(database.save_response(
                        student["id"], question["id"], answer
                    ))

                with database.get_connection() as connection:
                    rows = connection.execute("""
                        SELECT orientation, answer, COUNT(*) AS response_count
                        FROM responses
                        GROUP BY orientation, answer
                    """).fetchall()
                    self.assertEqual(
                        len(connection.execute("SELECT * FROM responses").fetchall()),
                        4
                    )

                self.assertEqual(
                    database.get_student_response(
                        student["id"], question["id"], orientation="A"
                    )["answer"],
                    "A"
                )
                self.assertEqual(
                    database.get_student_response(
                        student["id"], question["id"], orientation="D"
                    )["answer"],
                    "D"
                )


if __name__ == "__main__":
    unittest.main()
