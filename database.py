"""
RotQR database module
Stores students, questions, and student responses.
"""

import sqlite3
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone

from config import DATABASE_PATH


def _new_qr_token(connection):
    """Create a short, unique uppercase token that fits a version-1 QR."""
    alphabet = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    while True:
        token = "".join(secrets.choice(alphabet) for _ in range(8))
        exists = connection.execute(
            "SELECT 1 FROM students WHERE qr_token = ?", (token,)
        ).fetchone()
        if not exists:
            return token


@contextmanager
def get_connection():
    """
    Open a database connection.
    Automatically commits if successful and rolls back if an error occurs.
    """
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row

    # Enable foreign-key validation for this connection.
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db():
    """Create the required tables if they do not already exist."""

    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_name TEXT NOT NULL,
                student_token TEXT NOT NULL UNIQUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question_text TEXT NOT NULL,
                option_a TEXT NOT NULL,
                option_b TEXT NOT NULL,
                option_c TEXT NOT NULL,
                option_d TEXT NOT NULL,
                correct_answer TEXT NOT NULL
                    CHECK (correct_answer IN ('A', 'B', 'C', 'D')),
                is_active INTEGER NOT NULL DEFAULT 0
                    CHECK (is_active IN (0, 1)),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS responses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                question_id INTEGER NOT NULL,
                answer TEXT NOT NULL
                    CHECK (answer IN ('A', 'B', 'C', 'D')),
                orientation TEXT NOT NULL
                    CHECK (orientation IN ('A', 'B', 'C', 'D')),
                is_correct INTEGER NOT NULL
                    CHECK (is_correct IN (0, 1)),
                submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (student_id)
                    REFERENCES students(id)
                    ON DELETE CASCADE,

                FOREIGN KEY (question_id)
                    REFERENCES questions(id)
                    ON DELETE CASCADE
            )
        """)

        # Ensure only one question can be active at a time.
        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            one_active_question
            ON questions(is_active)
            WHERE is_active = 1
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS classes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_name TEXT NOT NULL,
                section TEXT NOT NULL,
                academic_year TEXT NOT NULL,
                is_archived INTEGER NOT NULL DEFAULT 0
                    CHECK (is_archived IN (0, 1)),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (class_name, section, academic_year)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS academic_years (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                academic_year TEXT NOT NULL UNIQUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        student_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(students)")
        }
        if "class_id" not in student_columns:
            connection.execute("""
                ALTER TABLE students
                ADD COLUMN class_id INTEGER REFERENCES classes(id)
                    ON DELETE SET NULL
            """)
        if "student_code" not in student_columns:
            connection.execute("""
                ALTER TABLE students ADD COLUMN student_code TEXT
            """)
        if "qr_token" not in student_columns:
            connection.execute("ALTER TABLE students ADD COLUMN qr_token TEXT")
        # Keep legacy student_token values valid for previously printed cards.
        # New cards use a separate compact QR token to reduce QR density.
        rows_missing_qr_token = connection.execute(
            "SELECT id FROM students WHERE qr_token IS NULL OR qr_token = ''"
        ).fetchall()
        for row in rows_missing_qr_token:
            connection.execute(
                "UPDATE students SET qr_token = ? WHERE id = ?",
                (_new_qr_token(connection), row["id"])
            )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS unique_student_qr_token "
            "ON students(qr_token) WHERE qr_token IS NOT NULL"
        )

        connection.execute("""
            DROP INDEX IF EXISTS unique_student_code_per_class
        """)
        connection.execute("""
            CREATE UNIQUE INDEX unique_student_code_per_class
            ON students(class_id, student_code COLLATE NOCASE)
            WHERE class_id IS NOT NULL AND student_code IS NOT NULL
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS student_class_memberships (
                student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
                PRIMARY KEY (student_id, class_id)
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO student_class_memberships (student_id, class_id)
            SELECT id, class_id FROM students WHERE class_id IS NOT NULL
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS tests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_id INTEGER NOT NULL REFERENCES classes(id)
                    ON DELETE RESTRICT,
                test_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'in_progress', 'completed')),
                current_position INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                started_at TIMESTAMP,
                completed_at TIMESTAMP
            )
        """)

        test_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(tests)")
        }

        if "created_by" not in test_columns:
            connection.execute(
                "ALTER TABLE tests ADD COLUMN created_by INTEGER"
            )
        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS one_test_in_progress
            ON tests(status)
            WHERE status = 'in_progress'
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS test_questions (
                test_id INTEGER NOT NULL REFERENCES tests(id)
                    ON DELETE CASCADE,
                question_id INTEGER NOT NULL REFERENCES questions(id)
                    ON DELETE RESTRICT,
                position INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'shared',
                PRIMARY KEY (test_id, question_id),
                UNIQUE (test_id, position)
            )
        """)
        test_question_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(test_questions)")
        }
        if "source" not in test_question_columns:
            connection.execute("""
                ALTER TABLE test_questions
                ADD COLUMN source TEXT NOT NULL DEFAULT 'shared'
            """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS test_drafts (
                id TEXT PRIMARY KEY,
                created_by INTEGER NOT NULL,
                test_name TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS draft_test_questions (
                draft_id TEXT NOT NULL REFERENCES test_drafts(id)
                    ON DELETE CASCADE,
                question_id INTEGER NOT NULL REFERENCES questions(id)
                    ON DELETE RESTRICT,
                position INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'shared',
                PRIMARY KEY (draft_id, question_id),
                UNIQUE (draft_id, position)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS dismissed_legacy_test_drafts (
                test_id INTEGER PRIMARY KEY
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO test_drafts
                (id, created_by, test_name, created_at, updated_at)
            SELECT 'legacy-test-' || id, created_by, test_name,
                   created_at, COALESCE(created_at, CURRENT_TIMESTAMP)
            FROM tests
            WHERE class_id IS NULL
              AND status = 'draft'
              AND created_by IS NOT NULL
              AND id NOT IN (
                  SELECT test_id FROM dismissed_legacy_test_drafts
              )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO draft_test_questions
                (draft_id, question_id, position, source)
            SELECT 'legacy-test-' || t.id, tq.question_id, tq.position, tq.source
            FROM tests t
            JOIN test_questions tq ON tq.test_id = t.id
            WHERE t.class_id IS NULL
              AND t.status = 'draft'
              AND t.created_by IS NOT NULL
              AND t.id NOT IN (
                  SELECT test_id FROM dismissed_legacy_test_drafts
              )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS test_students (
                test_id INTEGER NOT NULL REFERENCES tests(id)
                    ON DELETE CASCADE,
                student_id INTEGER NOT NULL REFERENCES students(id)
                    ON DELETE RESTRICT,
                student_code TEXT NOT NULL,
                student_name TEXT NOT NULL,
                PRIMARY KEY (test_id, student_id)
            )
        """)

        response_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(responses)")
        }
        response_sql_row = connection.execute("""
            SELECT sql FROM sqlite_master
            WHERE type = 'table' AND name = 'responses'
        """).fetchone()
        response_sql = response_sql_row["sql"] or ""
        needs_response_rebuild = (
            "test_id" not in response_columns
            or "UNIQUE (student_id, question_id)" in response_sql
            or ("orientation" not in response_columns and "test_id" in response_columns)
        )
        if needs_response_rebuild:
            source_has_test_id = "test_id" in response_columns
            source_has_orientation = "orientation" in response_columns
            connection.execute("""
                CREATE TABLE responses_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id INTEGER NOT NULL REFERENCES students(id)
                        ON DELETE CASCADE,
                    question_id INTEGER NOT NULL REFERENCES questions(id)
                        ON DELETE CASCADE,
                    test_id INTEGER REFERENCES tests(id)
                        ON DELETE CASCADE,
                    answer TEXT NOT NULL
                        CHECK (answer IN ('A', 'B', 'C', 'D')),
                    orientation TEXT NOT NULL
                        CHECK (orientation IN ('A', 'B', 'C', 'D')),
                    is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
                    submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            test_select = "test_id" if source_has_test_id else "NULL"
            orientation_select = "orientation" if source_has_orientation else "answer"
            connection.execute(f"""
                INSERT INTO responses_new
                    (id, student_id, question_id, test_id, answer, orientation,
                     is_correct, submitted_at)
                SELECT id, student_id, question_id, {test_select}, answer,
                       {orientation_select}, is_correct, submitted_at
                FROM responses
            """)
            connection.execute("DROP TABLE responses")
            connection.execute("""
                ALTER TABLE responses_new RENAME TO responses
            """)

        connection.execute("DROP INDEX IF EXISTS unique_response_per_test_question")
        connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS unique_response_per_test_question_orientation
            ON responses(
                student_id,
                question_id,
                COALESCE(test_id, 0),
                orientation
            )
        """)

        # Preserve the existing roster by placing legacy global students in a
        # single class. Their QR tokens remain unchanged and continue to scan.
        has_classes = connection.execute(
            "SELECT 1 FROM classes LIMIT 1"
        ).fetchone()
        has_unassigned_students = connection.execute("""
            SELECT 1 FROM students WHERE class_id IS NULL LIMIT 1
        """).fetchone()
        if not has_classes and has_unassigned_students:
            cursor = connection.execute("""
                INSERT INTO classes (class_name, section, academic_year)
                VALUES ('Legacy Class', 'General', 'Existing')
            """)
            legacy_class_id = cursor.lastrowid
            connection.execute("""
                UPDATE students
                SET class_id = ?, student_code = student_token
                WHERE class_id IS NULL
            """, (legacy_class_id,))
        else:
            connection.execute("""
                UPDATE students
                SET student_code = student_token
                WHERE class_id IS NOT NULL AND student_code IS NULL
            """)


def _active_school_id():
    """Return the logged-in School Admin/Teacher school, if a request session exists."""
    try:
        from flask import has_request_context
        if not has_request_context():
            return None
        import auth_module
        user = auth_module.current_user()
        if user and user.get("role") in ("admin", "teacher"):
            # A school-scoped account without a school assignment must never
            # fall back to platform-wide data access.
            return user.get("school_id") if user.get("school_id") is not None else -1
    except Exception:
        return None
    return None


# --------------------------------------------------
# STUDENT FUNCTIONS
# --------------------------------------------------

def add_student(
    student_name,
    student_token=None,
    class_id=None,
    student_code=None
):
    """
    Add a student to the database.

    If no token is provided, generate a unique QR token.
    Returns the new student's database ID.
    """

    if not isinstance(student_name, str):
        raise ValueError("Student name is required.")
    student_name = student_name.strip()

    if not student_name:
        raise ValueError("Student name cannot be empty.")

    if student_token is None:
        student_token = secrets.token_urlsafe(16)
    if class_id is not None and (
        not isinstance(student_code, str) or not student_code.strip()
    ):
        raise ValueError("Student code is required for a class student.")

    with get_connection() as connection:
        school_id = _active_school_id()
        if class_id is not None:
            class_row = connection.execute(
                "SELECT school_id FROM classes WHERE id = ?", (class_id,)
            ).fetchone()
            if not class_row or (school_id is not None and class_row["school_id"] != school_id):
                raise ValueError("The selected class does not belong to your school.")
        qr_token = _new_qr_token(connection)
        cursor = connection.execute("""
            INSERT INTO students (
                student_name, student_token, qr_token, class_id, student_code, school_id
            )
            VALUES (?, ?, ?, ?, ?, COALESCE(
                (SELECT school_id FROM classes WHERE id = ?), ?
            ))
        """, (
            student_name,
            student_token,
            qr_token,
            class_id,
            student_code.strip() if student_code else None,
            class_id,
            school_id
        ))

        if class_id is not None:
            connection.execute("""
                INSERT OR IGNORE INTO student_class_memberships (student_id, class_id)
                VALUES (?, ?)
            """, (cursor.lastrowid, class_id))
        return cursor.lastrowid


def get_students(class_id=None):
    """Return all registered students, optionally scoped to a class."""

    with get_connection() as connection:
        if class_id is None:
            school_id = _active_school_id()
            if school_id is None:
                rows = connection.execute("""
                    SELECT id, student_name, student_token, qr_token, student_code,
                           class_id, created_at
                    FROM students ORDER BY student_name
                """).fetchall()
            else:
                rows = connection.execute("""
                    SELECT id, student_name, student_token, qr_token, student_code,
                           class_id, created_at
                    FROM students WHERE school_id = ?
                    ORDER BY student_name
                """, (school_id,)).fetchall()
        else:
            school_id = _active_school_id()
            rows = connection.execute("""
                SELECT DISTINCT s.id, s.student_name, s.student_token, s.qr_token,
                       s.student_code, s.class_id, s.created_at
                FROM students s
                JOIN classes c ON c.id = ?
                WHERE (s.class_id = ? OR s.id IN (
                    SELECT student_id FROM student_class_memberships WHERE class_id = ?
                )) AND (? IS NULL OR (c.school_id = ? AND s.school_id = ?))
                ORDER BY s.student_name
            """, (class_id, class_id, class_id, school_id, school_id, school_id)).fetchall()

        return [dict(row) for row in rows]


def get_student_by_token(student_token):
    """Find a student using the token stored inside their QR code."""

    with get_connection() as connection:
        school_id = _active_school_id()
        row = connection.execute("""
            SELECT id, student_name, student_token, qr_token, student_code, class_id
            FROM students
            WHERE (student_token = ? OR qr_token = ?)
              AND (? IS NULL OR school_id = ?)
        """, (student_token, student_token, school_id, school_id)).fetchone()

        return dict(row) if row else None


def get_student_by_id(student_id):
    """Find a student using the stable database ID printed in new QR cards."""
    if isinstance(student_id, bool):
        return None
    try:
        student_id = int(student_id)
    except (TypeError, ValueError):
        return None
    if student_id <= 0:
        return None

    with get_connection() as connection:
        school_id = _active_school_id()
        row = connection.execute("""
            SELECT id, student_name, student_token, qr_token, student_code, class_id
            FROM students
            WHERE id = ? AND (? IS NULL OR school_id = ?)
        """, (student_id, school_id, school_id)).fetchone()

        return dict(row) if row else None


# --------------------------------------------------
# QUESTION FUNCTIONS
# --------------------------------------------------

def add_question(
    question_text,
    option_a,
    option_b,
    option_c,
    option_d,
    correct_answer
):
    """
    Add a new MCQ question.
    New questions are inactive by default.
    Returns the new question ID.
    """

    question_text = question_text.strip()
    correct_answer = correct_answer.strip().upper()

    if not question_text:
        raise ValueError("Question text cannot be empty.")

    if correct_answer not in ("A", "B", "C", "D"):
        raise ValueError("Correct answer must be A, B, C, or D.")

    with get_connection() as connection:
        cursor = connection.execute("""
            INSERT INTO questions (
                question_text,
                option_a,
                option_b,
                option_c,
                option_d,
                correct_answer
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            question_text,
            option_a,
            option_b,
            option_c,
            option_d,
            correct_answer
        ))

        return cursor.lastrowid


def get_questions():
    """Return all questions."""

    with get_connection() as connection:
        rows = connection.execute("""
            SELECT q.*,
                   COUNT(tq.test_id) AS test_count
            FROM questions q
            LEFT JOIN test_questions tq ON tq.question_id = q.id
            GROUP BY q.id
            ORDER BY q.id DESC
        """).fetchall()

        return [dict(row) for row in rows]


def get_question_by_id(question_id):
    """Return one question using its ID."""

    with get_connection() as connection:
        row = connection.execute("""
            SELECT *
            FROM questions
            WHERE id = ?
        """, (question_id,)).fetchone()

        return dict(row) if row else None


def update_question(question_id, question_text, option_a, option_b, option_c,
                    option_d, correct_answer):
    values = (question_text, option_a, option_b, option_c, option_d)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError("Question text and all four options are required.")
    if not isinstance(correct_answer, str) or correct_answer.strip().upper() not in (
        "A", "B", "C", "D"
    ):
        raise ValueError("Correct answer must be A, B, C, or D.")
    with get_connection() as connection:
        has_responses = connection.execute("""
            SELECT 1 FROM responses WHERE question_id = ? LIMIT 1
        """, (question_id,)).fetchone()
        if has_responses:
            raise ValueError("A question with saved responses cannot be edited.")
        locked = connection.execute("""
            SELECT 1
            FROM test_questions tq JOIN tests t ON t.id = tq.test_id
            WHERE tq.question_id = ? AND t.status != 'draft'
            LIMIT 1
        """, (question_id,)).fetchone()
        if locked:
            raise ValueError("A question in a started test cannot be edited.")
        cursor = connection.execute("""
            UPDATE questions
            SET question_text = ?, option_a = ?, option_b = ?,
                option_c = ?, option_d = ?, correct_answer = ?
            WHERE id = ?
        """, (
            *(value.strip() for value in values),
            correct_answer.strip().upper(),
            question_id
        ))
        return cursor.rowcount == 1


def delete_question(question_id):
    with get_connection() as connection:
        has_responses = connection.execute("""
            SELECT 1 FROM responses WHERE question_id = ? LIMIT 1
        """, (question_id,)).fetchone()
        if has_responses:
            raise ValueError("A question with saved responses cannot be deleted.")
        referenced = connection.execute("""
            SELECT 1 FROM test_questions
            WHERE question_id = ? LIMIT 1
        """, (question_id,)).fetchone()
        if referenced:
            raise ValueError("Remove this question from its test before deleting it.")
        cursor = connection.execute("""
            DELETE FROM questions WHERE id = ?
        """, (question_id,))
        return cursor.rowcount == 1


def activate_question(question_id):
    """
    Activate the selected question and deactivate all others.
    Returns True if the question exists and was activated.
    """

    with get_connection() as connection:

        question = connection.execute("""
            SELECT id
            FROM questions
            WHERE id = ?
        """, (question_id,)).fetchone()

        if question is None:
            return False

        # Deactivate the current active question first.
        connection.execute("""
            UPDATE questions
            SET is_active = 0
            WHERE is_active = 1
        """)

        # Activate the selected question.
        connection.execute("""
            UPDATE questions
            SET is_active = 1
            WHERE id = ?
        """, (question_id,))

        return True


def get_active_question():
    """Return the currently active question, if any."""

    with get_connection() as connection:
        row = connection.execute("""
            SELECT *
            FROM questions
            WHERE is_active = 1
            LIMIT 1
        """).fetchone()

        return dict(row) if row else None


# --------------------------------------------------
# RESPONSE FUNCTIONS
# --------------------------------------------------

def get_student_response(student_id, question_id, test_id=None, orientation=None):
    """Return the latest response, optionally for one orientation."""

    with get_connection() as connection:
        params = [student_id, question_id]
        test_clause = "test_id IS NULL" if test_id is None else "test_id = ?"
        if test_id is not None:
            params.append(test_id)

        orientation_clause = ""
        if orientation is not None:
            orientation = orientation.strip().upper()
            orientation_clause = " AND orientation = ?"
            params.append(orientation)

        row = connection.execute(f"""
            SELECT *
            FROM responses
            WHERE student_id = ? AND question_id = ? AND {test_clause}
            {orientation_clause}
            ORDER BY submitted_at DESC, id DESC
            LIMIT 1
        """, params).fetchone()

        return dict(row) if row else None


def save_response(student_id, question_id, answer, test_id=None):
    """
    Save a student's answer.

    Returns True when the current response for this orientation is saved.
    A repeated scan updates that orientation rather than creating duplicates.

    Correctness is calculated using the question's answer key.
    """

    answer = answer.strip().upper()

    if answer not in ("A", "B", "C", "D"):
        raise ValueError("Answer must be A, B, C, or D.")

    with get_connection() as connection:

        question = connection.execute("""
            SELECT correct_answer
            FROM questions
            WHERE id = ?
        """, (question_id,)).fetchone()

        if question is None:
            raise ValueError("Question does not exist.")

        is_correct = int(answer == question["correct_answer"])

        submitted_at = datetime.now(timezone.utc).isoformat(
            timespec="microseconds"
        )
        cursor = connection.execute("""
            UPDATE responses
            SET answer = ?,
                is_correct = ?,
                submitted_at = ?
            WHERE student_id = ?
              AND question_id = ?
              AND ((? IS NULL AND test_id IS NULL) OR test_id = ?)
              AND orientation = ?
        """, (answer, is_correct, submitted_at, student_id, question_id,
              test_id, test_id, answer))

        if cursor.rowcount == 0:
            cursor = connection.execute("""
                INSERT INTO responses (
                    student_id,
                    question_id,
                    test_id,
                    answer,
                    orientation,
                    is_correct,
                    submitted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                student_id,
                question_id,
                test_id,
                answer,
                answer,
                is_correct,
                submitted_at
            ))

        return cursor.rowcount == 1


# --------------------------------------------------
# RESULT FUNCTIONS
# --------------------------------------------------

def get_question_results(question_id):
    """Return all responses submitted for a question."""

    with get_connection() as connection:
        rows = connection.execute("""
            SELECT
                students.id AS student_id,
                students.student_name,
                responses.answer,
                responses.is_correct,
                responses.submitted_at
            FROM responses
            JOIN students
                ON students.id = responses.student_id
            WHERE responses.question_id = ?
            ORDER BY responses.submitted_at DESC, responses.id DESC
        """, (question_id,)).fetchall()

        latest_by_student = {}
        for row in rows:
            latest_by_student.setdefault(row["student_id"], dict(row))
        return sorted(
            latest_by_student.values(),
            key=lambda response: response["student_name"].lower()
        )


def get_active_question_results():
    """
    Return response counts for the active question.

    Includes:
        total students
        submitted responses
        correct responses
        incorrect responses
    """

    active_question = get_active_question()

    if active_question is None:
        return None

    question_id = active_question["id"]

    with get_connection() as connection:

        total_students = connection.execute("""
            SELECT COUNT(*) AS total
            FROM students
        """).fetchone()["total"]

        result = connection.execute("""
            SELECT
                COUNT(*) AS submitted,
                SUM(is_correct = 1) AS correct,
                SUM(is_correct = 0) AS incorrect
            FROM responses
            WHERE question_id = ?
        """, (question_id,)).fetchone()

        return {
            "question": active_question,
            "total_students": total_students,
            "submitted": result["submitted"] or 0,
            "correct": result["correct"] or 0,
            "incorrect": result["incorrect"] or 0
        }


# --------------------------------------------------
# CLASS MANAGEMENT
# --------------------------------------------------

def normalize_key(value):
    return "".join(
        str(value or "").lower().replace("—", "").replace("–", "").replace("-", "").split()
    )


def normalize_section(value):
    text = str(value or "").strip()
    if text.lower().startswith("section"):
        text = text[7:].strip()
    return "".join(text.upper().split())


def normalize_class_name(value):
    import re
    match = re.search(r"(\d+)", str(value or ""))
    if match:
        number = str(int(match.group(1)))
        return f"Class {number}"
    return str(value or "").strip()


def class_number(value):
    import re
    match = re.search(r"(\d+)", str(value or ""))
    return int(match.group(1)) if match else None


def validate_class_number(value):
    """Reject class levels outside the supported school range (1–12)."""
    number = class_number(value)
    if number is not None and number > 12:
        raise ValueError("Class 13 is not a valid class. The maximum permitted class is Class 12.")
    if number is None or number < 1:
        raise ValueError("Enter a valid class number from Class 1 to Class 12.")
    return number


def previous_academic_year(value):
    parts = _year_parts(value)
    if not parts:
        return None
    first, second = parts
    return f"{first - 1}-{second - 1}"


def get_academic_years():
    """Return only the academic regulations belonging to the active school."""
    school_id = _active_school_id()
    with get_connection() as connection:
        if school_id is None:
            rows = connection.execute("""
                SELECT academic_year FROM academic_years
                UNION SELECT academic_year FROM classes
                ORDER BY academic_year
            """).fetchall()
        else:
            rows = connection.execute("""
                SELECT academic_year FROM academic_years WHERE school_id = ?
                UNION SELECT academic_year FROM classes WHERE school_id = ?
                ORDER BY academic_year
            """, (school_id, school_id)).fetchall()
        return [row["academic_year"] for row in rows]


def _year_parts(value):
    import re
    match = re.match(
        r"\s*(\d{4})\s*[—–-]\s*(\d{2}|\d{4})\s*$",
        str(value or "")
    )
    if not match:
        return None
    first = int(match.group(1))
    second_text = match.group(2)
    second = int(second_text) if len(second_text) == 4 else int(
        f"{first // 100}{second_text}"
    )
    if second < first:
        second += 100
    return first, second


def next_academic_year():
    import re
    years = get_academic_years()
    parsed = [(parts[0], year) for year in years if (parts := _year_parts(year))]
    if not parsed:
        raise ValueError("No existing academic year regulation was found.")
    latest = max(parsed, key=lambda item: item[0])[1]
    match = re.match(
        r"\s*(\d{4})\s*[—–-]\s*(\d{2}|\d{4})\s*$",
        latest
    )
    first = int(match.group(1))
    second_text = match.group(2)
    next_year = (
        f"{first + 1}-{int(second_text) + 1}"
        if len(second_text) == 4
        else f"{first + 1}-{str((int(second_text) + 1) % 100).zfill(2)}"
    )
    return latest, next_year


def create_next_academic_year():
    _, next_year = next_academic_year()
    school_id = _active_school_id()
    if school_id is None:
        raise ValueError("A school account is required to create an academic regulation.")
    with get_connection() as connection:
        for row in connection.execute(
            "SELECT academic_year FROM academic_years WHERE school_id = ?", (school_id,)
        ).fetchall():
            if normalize_key(row["academic_year"]) == normalize_key(next_year):
                raise ValueError("The next academic year already exists.")
        try:
            connection.execute(
                "INSERT INTO academic_years (academic_year, school_id) VALUES (?, ?)",
                (next_year, school_id)
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("The next academic year already exists.") from error
    return next_year


def create_academic_regulation(year):
    import re
    text = str(year or "").strip()
    match = re.fullmatch(r"(\d{4})-(\d{4})", text)
    if not match:
        raise ValueError("Academic year must use YYYY-YYYY format.")
    start, end = (int(match.group(1)), int(match.group(2)))
    if end != start + 1:
        raise ValueError("The ending year must be one year after the starting year.")
    school_id = _active_school_id()
    if school_id is None:
        raise ValueError("A school account is required to create an academic regulation.")
    years = get_academic_years()
    if years:
        parsed = [(parts[0], year) for year in years if (parts := _year_parts(year))]
        if parsed:
            previous = max(parsed, key=lambda item: item[0])[1]
            previous_parts = _year_parts(previous)
            if previous_parts and start != previous_parts[1]:
                raise ValueError(
                    "The new regulation must progress chronologically from "
                    "the immediately preceding academic year."
                )
    with get_connection() as connection:
        for row in connection.execute(
            "SELECT academic_year FROM academic_years WHERE school_id = ?", (school_id,)
        ).fetchall():
            if normalize_key(row["academic_year"]) == normalize_key(text):
                raise ValueError("That academic regulation already exists.")
        connection.execute(
            "INSERT INTO academic_years (academic_year, school_id) VALUES (?, ?)",
            (text, school_id)
        )
    return text


def get_carry_forward_options(year):
    previous = previous_academic_year(year)
    if not previous:
        return {"previous_academic_year": None, "classes": []}
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT c.id, c.class_name, c.section, c.academic_year,
                   COUNT(DISTINCT s.id) AS student_count
            FROM classes c
            LEFT JOIN students s ON s.class_id = c.id
            WHERE c.is_archived = 0 AND (? IS NULL OR c.school_id = ?)
            GROUP BY c.id
            ORDER BY c.class_name, c.section
        """, (_active_school_id(), _active_school_id())).fetchall()
    entries = []
    for row in rows:
        if normalize_key(row["academic_year"]) != normalize_key(previous):
            continue
        number = class_number(row["class_name"])
        # Class 12 is the graduating year. It must not be promoted to
        # Class 13 or copied into the next academic regulation.
        if number is None or number >= 12:
            continue
        entries.append({
            "class_id": row["id"],
            "class_name": normalize_class_name(row["class_name"]),
            "section": normalize_section(row["section"]),
            "destination_class_name": f"Class {number + 1}",
            "student_count": row["student_count"]
        })
    return {"previous_academic_year": previous, "classes": entries}


def carry_forward_classes(year, class_ids):
    import re
    previous = previous_academic_year(year)
    if not previous:
        raise ValueError("There is no previous academic regulation.")
    selected = {int(class_id) for class_id in (class_ids or [])}
    if not selected:
        return []
    with get_connection() as connection:
        school_id = _active_school_id()
        created = []
        for class_id in selected:
            source = connection.execute(
                "SELECT * FROM classes WHERE id = ? AND (? IS NULL OR school_id = ?)",
                (class_id, school_id, school_id)
            ).fetchone()
            if (not source
                    or normalize_key(source["academic_year"]) != normalize_key(previous)):
                raise ValueError("A selected source class is not in the previous regulation.")
            source_number = class_number(source["class_name"])
            if source_number is not None and source_number > 12:
                raise ValueError("Class 13 is not a valid class. The maximum permitted class is Class 12.")
            # Students progress by one class each academic year. Class 12 is
            # the final school year, so those students graduate and are not
            # copied into a Class 13 destination.
            if source_number is None or source_number >= 12:
                raise ValueError("Class 12 is the graduating class and cannot be carried forward.")
            destination_name = f"Class {source_number + 1}"
            destination_section = normalize_section(source["section"])
            collision = None
            for candidate in connection.execute(
                "SELECT id, class_name, section, academic_year FROM classes WHERE school_id = ?",
                (source["school_id"],)
            ).fetchall():
                if (normalize_class_name(candidate["class_name"]) == destination_name
                        and normalize_section(candidate["section"]) == destination_section
                        and normalize_key(candidate["academic_year"]) == normalize_key(year)):
                    collision = candidate
                    break
            if collision:
                destination_id = collision["id"]
            else:
                cursor = connection.execute("""
                    INSERT INTO classes (class_name, section, academic_year, school_id)
                    VALUES (?, ?, ?, ?)
                """, (destination_name, destination_section, year, source["school_id"]))
                destination_id = cursor.lastrowid
            for student in connection.execute(
                "SELECT id FROM students WHERE class_id = ?", (class_id,)
            ).fetchall():
                connection.execute("""
                    INSERT OR IGNORE INTO student_class_memberships
                    (student_id, class_id) VALUES (?, ?)
                """, (student["id"], destination_id))
            created.append(destination_id)
        return created


def create_class(class_name, section, academic_year):
    values = (class_name, section, academic_year)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError("Class name, section, and academic year are required.")

    with get_connection() as connection:
        validate_class_number(class_name)
        normalized_class = normalize_class_name(class_name)
        normalized_section = normalize_section(section)
        school_id = _active_school_id()
        for row in connection.execute(
            "SELECT id, class_name, section, academic_year FROM classes WHERE (? IS NULL OR school_id = ?)",
            (school_id, school_id)
        ).fetchall():
            if (normalize_class_name(row["class_name"]) == normalized_class
                    and normalize_section(row["section"]) == normalized_section
                    and normalize_key(row["academic_year"]) == normalize_key(academic_year)):
                raise ValueError("That class, section, and academic year already exist.")
        cursor = connection.execute("""
            INSERT INTO classes (class_name, section, academic_year, school_id)
            VALUES (?, ?, ?, ?)
        """, (normalized_class, normalized_section, values[-1].strip(), school_id))
        connection.execute(
            "INSERT OR IGNORE INTO academic_years (academic_year, school_id) VALUES (?, ?)",
            (values[-1].strip(), school_id)
        )
        return cursor.lastrowid


def class_exists(class_name, section, academic_year):
    validate_class_number(class_name)
    canonical_name = normalize_class_name(class_name)
    canonical_section = normalize_section(section)
    with get_connection() as connection:
        school_id = _active_school_id()
        for row in connection.execute(
            "SELECT class_name, section, academic_year FROM classes WHERE (? IS NULL OR school_id = ?)",
            (school_id, school_id)
        ).fetchall():
            if (normalize_class_name(row["class_name"]) == canonical_name
                    and normalize_section(row["section"]) == canonical_section
                    and normalize_key(row["academic_year"]) == normalize_key(academic_year)):
                return True
    return False


def get_promotion_eligibility(class_name, section, academic_year):
    target_number = validate_class_number(class_name)
    if target_number < 2:
        return None
    previous_year = previous_academic_year(academic_year)
    if not previous_year:
        return None
    source_name = f"Class {target_number - 1}"
    target_section = normalize_section(section)
    with get_connection() as connection:
        school_id = _active_school_id()
        source_classes = [
            dict(row) for row in connection.execute("""
                SELECT id, class_name, section, academic_year
                FROM classes
                WHERE is_archived = 0 AND (? IS NULL OR school_id = ?)
            """, (school_id, school_id)).fetchall()
            if normalize_key(row["academic_year"]) == normalize_key(previous_year)
            and normalize_class_name(row["class_name"]) == source_name
            and normalize_section(row["section"]) == target_section
        ]
        if not source_classes:
            return {
                "previous_academic_year": previous_year,
                "source_class": source_name,
                "student_ids": [],
                "count": 0
            }
        placeholders = ",".join("?" for _ in source_classes)
        rows = connection.execute(
            f"SELECT id FROM students WHERE class_id IN ({placeholders}) AND (? IS NULL OR school_id = ?)",
            [row["id"] for row in source_classes] + [school_id, school_id]
        ).fetchall()
        ids = [row["id"] for row in rows]
        return {
            "previous_academic_year": previous_year,
            "source_class": source_name,
            "student_ids": ids,
            "count": len(ids),
            "sections": [{
                "source_section": target_section,
                "destination_section": target_section,
                "count": len(ids)
            }] if ids else []
        }


def create_class_with_promotion(class_name, section, academic_year, promotion):
    if promotion not in (None, "continue", "create_new"):
        raise ValueError("Invalid student promotion choice.")
    values = (class_name, section, academic_year)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError("Class name, section, and academic year are required.")
    validate_class_number(class_name)
    canonical_name = normalize_class_name(class_name)
    canonical_section = normalize_section(section)
    with get_connection() as connection:
        existing = None
        for row in connection.execute(
            "SELECT id, class_name, section, academic_year FROM classes WHERE (? IS NULL OR school_id = ?)",
            (_active_school_id(), _active_school_id())
        ).fetchall():
            if (normalize_class_name(row["class_name"]) == canonical_name
                    and normalize_section(row["section"]) == canonical_section
                    and normalize_key(row["academic_year"]) == normalize_key(academic_year)):
                existing = dict(row)
                break
        if existing:
            class_id = existing["id"]
        else:
            cursor = connection.execute("""
                INSERT INTO classes (class_name, section, academic_year, school_id)
                VALUES (?, ?, ?, ?)
            """, (canonical_name, canonical_section, academic_year.strip(), _active_school_id()))
            class_id = cursor.lastrowid
            connection.execute(
                "INSERT OR IGNORE INTO academic_years (academic_year, school_id) VALUES (?, ?)",
                (academic_year.strip(), _active_school_id())
            )

        if promotion == "continue":
            eligibility = get_promotion_eligibility(
                canonical_name, canonical_section, academic_year
            )
            for student_id in (eligibility or {}).get("student_ids", []):
                connection.execute(
                    "INSERT OR IGNORE INTO student_class_memberships "
                    "(student_id, class_id) VALUES (?, ?)",
                    (student_id, class_id)
                )
        return class_id



def get_classes(include_archived=False):
    with get_connection() as connection:
        query = """
            SELECT
                c.id,
                c.class_name,
                c.section,
                c.academic_year,
                c.is_archived,
                COUNT(DISTINCT scm.student_id) AS student_count,
                COUNT(DISTINCT t.id) AS test_count
            FROM classes c
            LEFT JOIN student_class_memberships scm
                ON scm.class_id = c.id
            LEFT JOIN tests t
                ON t.class_id = c.id
        """
        filters = []
        params = []
        if not include_archived:
            filters.append("c.is_archived = 0")
        school_id = _active_school_id()
        if school_id is not None:
            filters.append("c.school_id = ?")
            params.append(school_id)
        if filters:
            query += " WHERE " + " AND ".join(filters)

        query += """
            GROUP BY c.id
            ORDER BY c.created_at DESC, c.id DESC
        """
        return [
            dict(row)
            for row in connection.execute(query, params).fetchall()
        ]


def get_class(class_id):
    with get_connection() as connection:
        school_id = _active_school_id()
        row = connection.execute("""
            SELECT * FROM classes
            WHERE id = ? AND (? IS NULL OR school_id = ?)
        """, (class_id, school_id, school_id)).fetchone()
        return dict(row) if row else None


def update_class(class_id, class_name, section, academic_year):
    values = (class_name, section, academic_year)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError("Class name, section, and academic year are required.")
    validate_class_number(class_name)
    with get_connection() as connection:
        normalized_class = normalize_class_name(class_name)
        normalized_section = normalize_section(section)
        school_id = _active_school_id()
        for row in connection.execute(
            "SELECT id, class_name, section, academic_year FROM classes WHERE (? IS NULL OR school_id = ?)",
            (school_id, school_id)
        ).fetchall():
            if row["id"] != class_id and (
                normalize_class_name(row["class_name"]) == normalized_class
                and normalize_section(row["section"]) == normalized_section
                and normalize_key(row["academic_year"]) == normalize_key(academic_year)
            ):
                raise ValueError("That class, section, and academic year already exist.")
        cursor = connection.execute("""
            UPDATE classes
            SET class_name = ?, section = ?, academic_year = ?
            WHERE id = ? AND (? IS NULL OR school_id = ?)
        """, (normalize_class_name(class_name), normalize_section(section), values[-1].strip(), class_id, school_id, school_id))
        return cursor.rowcount == 1


def set_class_archived(class_id, archived):
    with get_connection() as connection:
        school_id = _active_school_id()
        cursor = connection.execute("""
            UPDATE classes SET is_archived = ?
            WHERE id = ? AND (? IS NULL OR school_id = ?)
        """, (int(bool(archived)), class_id, school_id, school_id))
        return cursor.rowcount == 1


def rollover_academic_year(previous_year, new_year, class_names, auto_increment=True):
    """Compatibility endpoint: promote selected class levels into a new year.

    Class 1 becomes Class 2, ..., Class 11 becomes Class 12. Class 12 is
    the graduating year and is never copied to Class 13.
    """
    previous = str(previous_year or "").strip()
    new = str(new_year or "").strip()
    if not previous or not new:
        raise ValueError("Previous and new academic years are required.")
    for name in (class_names or []):
        validate_class_number(name)
    selected = {normalize_class_name(name) for name in (class_names or [])}
    if not selected:
        return []
    school_id = _active_school_id()
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT id, class_name, academic_year
            FROM classes
            WHERE is_archived = 0 AND (? IS NULL OR school_id = ?)
        """, (school_id, school_id)).fetchall()
        existing_years = {normalize_key(row["academic_year"]) for row in rows}
        if normalize_key(previous) not in existing_years:
            raise ValueError("Previous academic year was not found.")
        if normalize_key(new) in existing_years:
            raise ValueError("The selected academic year already exists.")
        class_ids = [
            row["id"] for row in rows
            if normalize_key(row["academic_year"]) == normalize_key(previous)
            and normalize_class_name(row["class_name"]) in selected
            and class_number(row["class_name"]) is not None
            and class_number(row["class_name"]) < 12
        ]
    return carry_forward_classes(new, class_ids)


def delete_class(class_id):
    with get_connection() as connection:
        school_id = _active_school_id()
        class_row = connection.execute("""
            SELECT is_archived FROM classes
            WHERE id = ? AND (? IS NULL OR school_id = ?)
        """, (class_id, school_id, school_id)).fetchone()
        if class_row is None:
            return False
        if not class_row["is_archived"]:
            raise ValueError("Archive this class before permanently deleting it.")

        has_tests = connection.execute("""
            SELECT 1 FROM tests WHERE class_id = ? LIMIT 1
        """, (class_id,)).fetchone()
        if has_tests:
            raise ValueError(
                "This class has tests and reports and cannot be permanently deleted."
            )
        connection.execute("""
            UPDATE students
            SET class_id = NULL, student_code = NULL
            WHERE class_id = ?
        """, (class_id,))
        cursor = connection.execute("""
            DELETE FROM classes WHERE id = ? AND (? IS NULL OR school_id = ?)
        """, (class_id, school_id, school_id))
        return cursor.rowcount == 1


def update_student(student_id, class_id, student_name, student_code):
    if not isinstance(student_name, str) or not student_name.strip():
        raise ValueError("Student name is required.")
    if not isinstance(student_code, str) or not student_code.strip():
        raise ValueError("Student code is required.")
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE students
            SET student_name = ?, student_code = ?
            WHERE id = ? AND class_id = ? AND (? IS NULL OR school_id = ?)
        """, (
            student_name.strip(),
            student_code.strip(),
            student_id,
            class_id,
            _active_school_id(),
            _active_school_id()
        ))
        return cursor.rowcount == 1


def remove_student_from_class(student_id, class_id):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE students
            SET class_id = NULL, student_code = NULL
            WHERE id = ? AND class_id = ? AND (? IS NULL OR school_id = ?)
        """, (student_id, class_id, _active_school_id(), _active_school_id()))
        return cursor.rowcount == 1


def import_students(class_id, students):
    if not isinstance(students, list) or not students:
        raise ValueError("A non-empty student list is required.")
    with get_connection() as connection:
        class_row = connection.execute("""
            SELECT id FROM classes WHERE id = ? AND is_archived = 0
              AND (? IS NULL OR school_id = ?)
        """, (class_id, _active_school_id(), _active_school_id())).fetchone()
        if class_row is None:
            raise ValueError("Class not found or archived.")

        codes = {}
        normalized = []
        for item in students:
            if not isinstance(item, dict):
                raise ValueError("Each student row must be an object.")
            code = item.get("student_code", item.get("student_token"))
            name = item.get("student_name")
            if not isinstance(code, str) or not code.strip():
                raise ValueError("Every imported student requires a student code.")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Every imported student requires a student name.")
            code = code.strip()
            name = name.strip()
            code_key = code.casefold()
            if code_key in codes:
                raise ValueError(f"Duplicate student code in import: {code}")
            codes[code_key] = code
            normalized.append((code, name))

        existing_codes = {
            row["student_code"].casefold()
            for row in connection.execute("""
                SELECT student_code FROM students WHERE class_id = ?
            """, (class_id,)).fetchall()
        }
        duplicate = set(codes).intersection(existing_codes)
        if duplicate:
            raise ValueError(
                "Student code already exists in this class: " +
                ", ".join(codes[code] for code in sorted(duplicate))
            )

        for code, name in normalized:
            cursor = connection.execute("""
                INSERT INTO students (student_name, student_token, qr_token, class_id, student_code, school_id)
                VALUES (?, ?, ?, ?, ?, (SELECT school_id FROM classes WHERE id = ?))
            """, (name, secrets.token_urlsafe(16), _new_qr_token(connection), class_id, code, class_id))
            connection.execute("""
                INSERT INTO student_class_memberships (student_id, class_id)
                VALUES (?, ?)
            """, (cursor.lastrowid, class_id))
        return len(normalized)


# --------------------------------------------------
# TEST WORKFLOW AND REPORT DATA
# --------------------------------------------------
def create_test(class_id, test_name, question_ids, created_by=None):
    if not isinstance(test_name, str) or not test_name.strip():
        raise ValueError("Test name is required.")

    if not isinstance(question_ids, list) or not question_ids:
        raise ValueError("Select at least one question.")

    if len(set(question_ids)) != len(question_ids):
        raise ValueError("A question cannot be selected more than once.")

    with get_connection() as connection:
        class_row = connection.execute("""
            SELECT id FROM classes
            WHERE id = ? AND is_archived = 0
              AND (? IS NULL OR school_id = ?)
        """, (class_id, _active_school_id(), _active_school_id())).fetchone()

        if class_row is None:
            raise ValueError("Class not found or archived.")

        question_count = connection.execute(
            "SELECT COUNT(*) FROM questions WHERE id IN (" +
            ",".join("?" for _ in question_ids) + ")",
            tuple(question_ids)
        ).fetchone()[0]

        if question_count != len(question_ids):
            raise ValueError("One or more selected questions do not exist.")

        cursor = connection.execute("""
            INSERT INTO tests (class_id, test_name, created_by)
            VALUES (?, ?, ?)
        """, (class_id, test_name.strip(), created_by))

        test_id = cursor.lastrowid

        connection.executemany("""
            INSERT INTO test_questions (test_id, question_id, position, source)
            VALUES (?, ?, ?, 'shared')
        """, [
            (test_id, question_id, position)
            for position, question_id in enumerate(question_ids, start=1)
        ])

        return test_id


def create_test_draft(test_name, created_by):
    if not isinstance(test_name, str) or not test_name.strip():
        raise ValueError("Test name is required.")
    with get_connection() as connection:
        draft_id = secrets.token_urlsafe(18)
        connection.execute("""
            INSERT INTO test_drafts (id, created_by, test_name)
            VALUES (?, ?, ?)
        """, (draft_id, created_by, test_name.strip()))
    return draft_id


def get_test_drafts(created_by):
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT d.id, d.test_name, d.created_at, NULL AS class_id,
                   NULL AS class_name, NULL AS section,
                   NULL AS academic_year, NULL AS is_archived,
                   COUNT(q.question_id) AS question_count
            FROM test_drafts d
            LEFT JOIN draft_test_questions q ON q.draft_id = d.id
            WHERE d.created_by = ?
            GROUP BY d.id
            ORDER BY d.created_at DESC, d.id DESC
        """, (created_by,)).fetchall()
    return [
        {**dict(row), "status": "draft", "kind": "draft"}
        for row in rows
    ]


def get_test_draft(draft_id):
    with get_connection() as connection:
        draft = connection.execute("""
            SELECT id, created_by, test_name, created_at, updated_at
            FROM test_drafts WHERE id = ?
        """, (draft_id,)).fetchone()
        if draft is None:
            return None
        result = dict(draft)
        result.update({
            "class_id": None,
            "class_name": None,
            "section": None,
            "academic_year": None,
            "is_archived": None,
            "status": "draft",
            "kind": "draft",
            "questions": [
                dict(row) for row in connection.execute("""
                    SELECT q.*, dq.position, dq.source
                    FROM draft_test_questions dq
                    JOIN questions q ON q.id = dq.question_id
                    WHERE dq.draft_id = ?
                    ORDER BY dq.position
                """, (draft_id,)).fetchall()
            ]
        })
        return result


def update_test_draft(draft_id, test_name):
    if not isinstance(test_name, str) or not test_name.strip():
        raise ValueError("Test name is required.")
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE test_drafts
            SET test_name = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (test_name.strip(), draft_id))
        return cursor.rowcount == 1


def _ensure_editable_test_draft(connection, draft_id):
    if not connection.execute("""
        SELECT 1 FROM test_drafts WHERE id = ?
    """, (draft_id,)).fetchone():
        raise ValueError("Draft test not found.")


def add_existing_questions_to_draft(draft_id, question_ids):
    if not isinstance(question_ids, list) or not question_ids:
        raise ValueError("Select at least one question from the shared bank.")
    if any(isinstance(question_id, bool) for question_id in question_ids):
        raise ValueError("Question IDs must be integers.")
    try:
        question_ids = list(dict.fromkeys(int(question_id) for question_id in question_ids))
    except (TypeError, ValueError):
        raise ValueError("Question IDs must be integers.")
    if any(question_id <= 0 for question_id in question_ids):
        raise ValueError("Question IDs must be positive integers.")

    with get_connection() as connection:
        _ensure_editable_test_draft(connection, draft_id)
        placeholders = ",".join("?" for _ in question_ids)
        found_ids = {
            row["id"] for row in connection.execute(
                f"SELECT id FROM questions WHERE id IN ({placeholders})",
                question_ids
            ).fetchall()
        }
        if found_ids != set(question_ids):
            raise ValueError("One or more selected questions do not exist.")
        existing_ids = {
            row["question_id"] for row in connection.execute("""
                SELECT question_id FROM draft_test_questions WHERE draft_id = ?
            """, (draft_id,)).fetchall()
        }
        position = connection.execute("""
            SELECT COALESCE(MAX(position), 0) FROM draft_test_questions
            WHERE draft_id = ?
        """, (draft_id,)).fetchone()[0]
        additions = []
        for question_id in question_ids:
            if question_id in existing_ids:
                continue
            position += 1
            additions.append((draft_id, question_id, position, "shared"))
        connection.executemany("""
            INSERT INTO draft_test_questions
                (draft_id, question_id, position, source)
            VALUES (?, ?, ?, ?)
        """, additions)
    return len(additions)


def _validate_test_question_values(questions, source):
    if not isinstance(questions, list) or not questions:
        raise ValueError("At least one question is required.")
    if source not in ("manual", "imported"):
        raise ValueError("Invalid question source.")
    for values in questions:
        if not isinstance(values, (tuple, list)) or len(values) != 6:
            raise ValueError("Each question must include text, four options, and an answer.")
        if any(not isinstance(value, str) or not value.strip() for value in values[:5]):
            raise ValueError("Question text and all four options are required.")
        if values[5].strip().upper() not in ("A", "B", "C", "D"):
            raise ValueError("Correct answer must be A, B, C, or D.")


def add_new_questions_to_draft(draft_id, questions, source):
    _validate_test_question_values(questions, source)
    with get_connection() as connection:
        _ensure_editable_test_draft(connection, draft_id)
        position = connection.execute("""
            SELECT COALESCE(MAX(position), 0) FROM draft_test_questions
            WHERE draft_id = ?
        """, (draft_id,)).fetchone()[0]
        for values in questions:
            cursor = connection.execute("""
                INSERT INTO questions (
                    question_text, option_a, option_b, option_c, option_d,
                    correct_answer
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                *(value.strip() for value in values[:5]),
                values[5].strip().upper()
            ))
            position += 1
            connection.execute("""
                INSERT INTO draft_test_questions
                    (draft_id, question_id, position, source)
                VALUES (?, ?, ?, ?)
            """, (draft_id, cursor.lastrowid, position, source))
    return len(questions)


def update_test_draft_question(draft_id, question_id, values):
    _validate_test_question_values([values], "manual")
    with get_connection() as connection:
        _ensure_editable_test_draft(connection, draft_id)
        existing = connection.execute("""
            SELECT dq.source
            FROM draft_test_questions dq
            WHERE dq.draft_id = ? AND dq.question_id = ?
        """, (draft_id, question_id)).fetchone()
        if existing is None:
            return False
        source = existing["source"] or "shared"
        origin_id = question_id
        if source.startswith("edited_copy:"):
            try:
                origin_id = int(source.split(":", 1)[1])
            except ValueError:
                origin_id = question_id
        question_values = (
            *(value.strip() for value in values[:5]),
            values[5].strip().upper()
        )
        if source == "shared":
            cursor = connection.execute("""
                INSERT INTO questions (
                    question_text, option_a, option_b, option_c, option_d,
                    correct_answer
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, question_values)
            connection.execute("""
                UPDATE draft_test_questions
                SET question_id = ?, source = ?
                WHERE draft_id = ? AND question_id = ?
            """, (
                cursor.lastrowid,
                f"edited_copy:{origin_id}",
                draft_id,
                question_id
            ))
        else:
            connection.execute("""
                UPDATE questions
                SET question_text = ?, option_a = ?, option_b = ?,
                    option_c = ?, option_d = ?, correct_answer = ?
                WHERE id = ?
            """, (*question_values, question_id))
    return True


def remove_test_draft_question(draft_id, question_id):
    with get_connection() as connection:
        _ensure_editable_test_draft(connection, draft_id)
        association = connection.execute("""
            SELECT source FROM draft_test_questions
            WHERE draft_id = ? AND question_id = ?
        """, (draft_id, question_id)).fetchone()
        if association is None:
            return False
        connection.execute("""
            DELETE FROM draft_test_questions
            WHERE draft_id = ? AND question_id = ?
        """, (draft_id, question_id))
        if association["source"] != "shared":
            connection.execute("""
                DELETE FROM questions
                WHERE id = ?
                  AND NOT EXISTS (
                      SELECT 1 FROM test_questions WHERE question_id = ?
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM draft_test_questions WHERE question_id = ?
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM responses WHERE question_id = ?
                  )
            """, (question_id, question_id, question_id, question_id))
    return True


def assign_test_draft(draft_id, class_id, created_by):
    if isinstance(class_id, bool):
        raise ValueError("A valid class is required.")
    try:
        class_id = int(class_id)
    except (TypeError, ValueError):
        raise ValueError("A valid class is required.")

    with get_connection() as connection:
        draft = connection.execute("""
            SELECT test_name FROM test_drafts
            WHERE id = ? AND created_by = ?
        """, (draft_id, created_by)).fetchone()
        if draft is None:
            raise ValueError("Draft test not found.")
        classroom = connection.execute("""
            SELECT id FROM classes WHERE id = ? AND is_archived = 0
        """, (class_id,)).fetchone()
        if classroom is None:
            raise ValueError("Class not found or archived.")
        questions = connection.execute("""
            SELECT question_id, position, source FROM draft_test_questions
            WHERE draft_id = ? ORDER BY position
        """, (draft_id,)).fetchall()
        if not questions:
            raise ValueError("Add at least one question before assigning the test.")
        legacy_test_id = None
        if draft_id.startswith("legacy-test-"):
            try:
                legacy_test_id = int(draft_id[len("legacy-test-"):])
            except ValueError:
                legacy_test_id = None
        legacy_test = None
        if legacy_test_id is not None:
            legacy_test = connection.execute("""
                SELECT id FROM tests
                WHERE id = ? AND class_id IS NULL
                  AND status = 'draft' AND created_by = ?
            """, (legacy_test_id, created_by)).fetchone()
        if legacy_test:
            test_id = legacy_test_id
            connection.execute("""
                UPDATE tests SET class_id = ?, test_name = ? WHERE id = ?
            """, (class_id, draft["test_name"], test_id))
            connection.execute(
                "DELETE FROM test_questions WHERE test_id = ?", (test_id,)
            )
        else:
            cursor = connection.execute("""
                INSERT INTO tests (class_id, test_name, created_by)
                VALUES (?, ?, ?)
            """, (class_id, draft["test_name"], created_by))
            test_id = cursor.lastrowid
        connection.executemany("""
            INSERT INTO test_questions
                (test_id, question_id, position, source)
            VALUES (?, ?, ?, ?)
        """, [
            (test_id, question["question_id"], question["position"], question["source"])
            for question in questions
        ])
        connection.execute("DELETE FROM test_drafts WHERE id = ?", (draft_id,))
    return get_test(test_id)


def delete_test_draft(draft_id, created_by):
    with get_connection() as connection:
        draft = connection.execute("""
            SELECT id FROM test_drafts WHERE id = ? AND created_by = ?
        """, (draft_id, created_by)).fetchone()
        if draft is None:
            return False
        if draft_id.startswith("legacy-test-"):
            try:
                legacy_test_id = int(draft_id[len("legacy-test-"):])
            except ValueError:
                legacy_test_id = None
            if legacy_test_id is not None:
                connection.execute("""
                    INSERT OR IGNORE INTO dismissed_legacy_test_drafts (test_id)
                    VALUES (?)
                """, (legacy_test_id,))
        private_question_ids = [
            row["question_id"] for row in connection.execute("""
                SELECT question_id FROM draft_test_questions
                WHERE draft_id = ? AND source != 'shared'
            """, (draft_id,)).fetchall()
        ]
        connection.execute("DELETE FROM test_drafts WHERE id = ?", (draft_id,))
        for question_id in private_question_ids:
            connection.execute("""
                DELETE FROM questions
                WHERE id = ?
                  AND NOT EXISTS (
                      SELECT 1 FROM test_questions WHERE question_id = ?
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM draft_test_questions WHERE question_id = ?
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM responses WHERE question_id = ?
                  )
            """, (question_id, question_id, question_id, question_id))
    return True


def get_tests(class_id=None, created_by=None):
    with get_connection() as connection:
        query = """
            SELECT t.*, c.class_name, c.section, c.academic_year,
                   c.is_archived,
                   COUNT(tq.question_id) AS question_count
            FROM tests t
            JOIN classes c ON c.id = t.class_id
            LEFT JOIN test_questions tq ON tq.test_id = t.id
        """

        conditions = []
        params = []
        school_id = _active_school_id()
        if school_id is not None:
            conditions.append("c.school_id = ?")
            params.append(school_id)

        if class_id is not None:
            conditions.append("t.class_id = ?")
            params.append(class_id)

        if created_by is not None:
            conditions.append("t.created_by = ?")
            params.append(created_by)

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " GROUP BY t.id ORDER BY t.created_at DESC, t.id DESC"

        return [
            dict(row)
            for row in connection.execute(query, params).fetchall()
        ]


def _delete_test_in_transaction(connection, test_id):
    test = connection.execute("""
        SELECT t.id, t.class_id, t.status, c.is_archived
        FROM tests t
        LEFT JOIN classes c ON c.id = t.class_id
        WHERE t.id = ?
    """, (test_id,)).fetchone()
    if test is None:
        return None
    if not test["is_archived"]:
        raise ValueError("Tests can only be deleted from an archived class.")

    exclusive_questions = connection.execute("""
        SELECT tq.question_id
        FROM test_questions tq
        WHERE tq.test_id = ?
          AND NOT EXISTS (
              SELECT 1
              FROM test_questions other
              WHERE other.question_id = tq.question_id
                AND other.test_id != tq.test_id
          )
          AND NOT EXISTS (
              SELECT 1
              FROM responses r
              WHERE r.question_id = tq.question_id
                AND (r.test_id IS NULL OR r.test_id != tq.test_id)
          )
    """, (test_id,)).fetchall()

    if test["status"] == "in_progress":
        connection.execute("""
            UPDATE questions SET is_active = 0
            WHERE id IN (
                SELECT question_id FROM test_questions WHERE test_id = ?
            )
        """, (test_id,))

    connection.execute("DELETE FROM tests WHERE id = ?", (test_id,))
    connection.executemany("""
        DELETE FROM questions WHERE id = ?
    """, [(row["question_id"],) for row in exclusive_questions])
    return {
        "id": test["id"],
        "class_id": test["class_id"],
        "status": test["status"]
    }


def delete_test(test_id):
    with get_connection() as connection:
        return _delete_test_in_transaction(connection, test_id)


def delete_tests_for_class(class_id):
    with get_connection() as connection:
        classroom = connection.execute("""
            SELECT is_archived FROM classes WHERE id = ?
        """, (class_id,)).fetchone()
        if classroom is None:
            return None
        if not classroom["is_archived"]:
            raise ValueError("Tests can only be deleted from an archived class.")

        test_ids = [
            row["id"] for row in connection.execute("""
                SELECT id FROM tests WHERE class_id = ? ORDER BY id
            """, (class_id,)).fetchall()
        ]
        deleted_tests = []
        for test_id in test_ids:
            deleted = _delete_test_in_transaction(connection, test_id)
            if deleted is not None:
                deleted_tests.append(deleted)
        return deleted_tests


def get_test(test_id):
    with get_connection() as connection:
        test = connection.execute("""
            SELECT t.*, c.class_name, c.section, c.academic_year, c.is_archived
            FROM tests t JOIN classes c ON c.id = t.class_id
            WHERE t.id = ? AND (? IS NULL OR c.school_id = ?)
        """, (test_id, _active_school_id(), _active_school_id())).fetchone()
        if test is None:
            return None
        result = dict(test)
        result["kind"] = "test"
        result["questions"] = [
            dict(row) for row in connection.execute("""
                SELECT q.*, tq.position, tq.source
                FROM test_questions tq
                JOIN questions q ON q.id = tq.question_id
                WHERE tq.test_id = ?
                ORDER BY tq.position
            """, (test_id,)).fetchall()
        ]
        return result


def get_active_test():
    with get_connection() as connection:
        row = connection.execute("""
            SELECT t.*, c.class_name, c.section, c.academic_year
            FROM tests t JOIN classes c ON c.id = t.class_id
            WHERE t.status = 'in_progress'
              AND (? IS NULL OR c.school_id = ?)
            LIMIT 1
        """, (_active_school_id(), _active_school_id())).fetchone()
        if row is None:
            return None
        test = dict(row)
        test["question_count"] = connection.execute("""
            SELECT COUNT(*)
            FROM test_questions
            WHERE test_id = ?
        """, (test["id"],)).fetchone()[0]
        question = connection.execute("""
            SELECT q.*
            FROM test_questions tq JOIN questions q ON q.id = tq.question_id
            WHERE tq.test_id = ? AND tq.position = ?
        """, (test["id"], test["current_position"])).fetchone()
        test["question"] = dict(question) if question else None
        return test


def is_test_student(test_id, student_id):
    with get_connection() as connection:
        return connection.execute("""
            SELECT 1 FROM test_students
            WHERE test_id = ? AND student_id = ?
        """, (test_id, student_id)).fetchone() is not None


def start_test(test_id):
    with get_connection() as connection:
        test = connection.execute("""
            SELECT * FROM tests WHERE id = ?
        """, (test_id,)).fetchone()
        if test is None:
            raise ValueError("Test not found.")
        if test["status"] != "draft":
            raise ValueError("Only a draft test can be started.")
        if test["class_id"] is None:
            raise ValueError("Assign the test to a class before starting it.")
        if connection.execute("""
            SELECT 1 FROM tests WHERE status = 'in_progress' LIMIT 1
        """).fetchone():
            raise ValueError("Another test is already in progress.")
        roster = connection.execute("""
            SELECT id, student_code, student_name
            FROM students WHERE class_id = ?
            ORDER BY student_name, id
        """, (test["class_id"],)).fetchall()
        if not roster:
            raise ValueError("Add at least one student before starting the test.")
        connection.executemany("""
            INSERT INTO test_students
                (test_id, student_id, student_code, student_name)
            VALUES (?, ?, ?, ?)
        """, [
            (test_id, student["id"], student["student_code"], student["student_name"])
            for student in roster
        ])
        question = connection.execute("""
            SELECT question_id FROM test_questions
            WHERE test_id = ? ORDER BY position LIMIT 1
        """, (test_id,)).fetchone()
        if question is None:
            raise ValueError("The test has no assigned questions.")
        connection.execute("""
            UPDATE questions SET is_active = 0 WHERE is_active = 1
        """)
        connection.execute("""
            UPDATE questions SET is_active = 1 WHERE id = ?
        """, (question["question_id"],))
        connection.execute("""
            UPDATE tests
            SET status = 'in_progress', current_position = 1,
                started_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (test_id,))
    return get_test(test_id)


def advance_test(test_id):
    with get_connection() as connection:
        test = connection.execute("""
            SELECT status, current_position FROM tests WHERE id = ?
        """, (test_id,)).fetchone()
        if test is None:
            raise ValueError("Test not found.")
        if test["status"] != "in_progress":
            raise ValueError("Test is not in progress.")
        next_question = connection.execute("""
            SELECT question_id, position FROM test_questions
            WHERE test_id = ? AND position > ?
            ORDER BY position LIMIT 1
        """, (test_id, test["current_position"])).fetchone()
        if next_question is None:
            raise ValueError("This is the final question. Finish the test.")
        connection.execute("""
            UPDATE questions SET is_active = 0 WHERE is_active = 1
        """)
        connection.execute("""
            UPDATE questions SET is_active = 1 WHERE id = ?
        """, (next_question["question_id"],))
        connection.execute("""
            UPDATE tests SET current_position = ? WHERE id = ?
        """, (next_question["position"], test_id))
    return get_active_test()


def finish_test(test_id):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE tests
            SET status = 'completed', completed_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'in_progress'
        """, (test_id,))
        if cursor.rowcount != 1:
            raise ValueError("Test is not in progress.")
        connection.execute("""
            UPDATE questions SET is_active = 0 WHERE is_active = 1
        """)
    return get_test(test_id)


def get_test_report(test_id):
    test = get_test(test_id)
    if test is None:
        raise ValueError("Test not found.")
    with get_connection() as connection:
        roster = connection.execute("""
            SELECT student_id, student_code, student_name
            FROM test_students WHERE test_id = ?
            ORDER BY student_name, student_id
        """, (test_id,)).fetchall()
        responses = connection.execute("""
            SELECT student_id, question_id, answer, is_correct,
                   submitted_at, id
            FROM responses
            WHERE test_id = ?
            ORDER BY submitted_at DESC, id DESC
        """, (test_id,)).fetchall()

    response_lookup = {}
    for row in responses:
        response_lookup.setdefault(
            (row["student_id"], row["question_id"]),
            dict(row)
        )
    students = []
    total_correct = 0
    total_wrong = 0
    total_unanswered = 0
    for student in roster:
        answers = []
        correct = 0
        wrong = 0
        unanswered = 0
        for question in test["questions"]:
            response = response_lookup.get(
                (student["student_id"], question["id"])
            )
            if response is None:
                answers.append({
                    "answer": None,
                    "is_correct": None,
                    "status": "unanswered"
                })
                unanswered += 1
            else:
                is_correct = bool(response["is_correct"])
                answers.append({
                    "answer": response["answer"],
                    "is_correct": is_correct,
                    "status": "correct" if is_correct else "wrong"
                })
                if is_correct:
                    correct += 1
                else:
                    wrong += 1
        total_correct += correct
        total_wrong += wrong
        total_unanswered += unanswered
        students.append({
            "student_id": student["student_id"],
            "student_code": student["student_code"],
            "student_name": student["student_name"],
            "answers": answers,
            "correct": correct,
            "wrong": wrong,
            "unanswered": unanswered,
            "score": f"{correct}/{len(test['questions'])}"
        })

    total_possible = len(students) * len(test["questions"])
    average_score = (
        round(total_correct / len(students), 2) if students else 0
    )
    highest_score = max((student["correct"] for student in students), default=0)
    test["students"] = students
    test["summary"] = {
        "total_students": len(students),
        "average_score": average_score,
        "highest_score": highest_score,
        "class_accuracy": (
            round(total_correct / total_possible * 100, 2)
            if total_possible else 0
        ),
        "total_correct": total_correct,
        "total_wrong": total_wrong,
        "total_unanswered": total_unanswered
    }
    return test


# --------------------------------------------------
# INITIALIZE DATABASE
# --------------------------------------------------

if __name__ == "__main__":
    init_db()
    print("RotQR database initialized successfully.")