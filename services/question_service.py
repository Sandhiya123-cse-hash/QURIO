"""
RotQR Question Service

Handles question creation, retrieval,
activation, and deactivation.
"""

import database


def parse_question_rows(rows):
    """Validate question rows accepted by the legacy metadata importer."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("At least one question row is required.")

    parsed = []
    seen_ids = set()
    for row_number, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Row {row_number} must be an object.")
        question_id = row.get("question_id")
        question_text = row.get("question_text")
        correct_answer = row.get("correct_answer")
        if not isinstance(question_id, str) or not question_id.strip():
            raise ValueError(f"Row {row_number}: question ID is required.")
        question_id = question_id.strip()
        if question_id.casefold() in seen_ids:
            raise ValueError(f"Duplicate question ID: {question_id}")
        seen_ids.add(question_id.casefold())
        if not isinstance(question_text, str) or not question_text.strip():
            raise ValueError(f"Row {row_number}: question text is required.")
        if not isinstance(correct_answer, str) or correct_answer.strip().upper() not in (
            "A", "B", "C", "D"
        ):
            raise ValueError(f"Row {row_number}: correct answer must be A, B, C, or D.")

        options = [row.get(f"option_{letter}") for letter in "abcd"]
        if any(option is not None for option in options) and any(
            not isinstance(option, str) or not option.strip()
            for option in options
        ):
            raise ValueError(f"Row {row_number}: all four options are required.")

        parsed.append({
            **row,
            "question_id": question_id,
            "question_text": question_text.strip(),
            "correct_answer": correct_answer.strip().upper()
        })
    return parsed


def create_question(
    question_text,
    option_a,
    option_b,
    option_c,
    option_d,
    correct_answer
):
    """Create a new MCQ question."""

    # Validate question text
    if not question_text or not question_text.strip():
        raise ValueError("Question text cannot be empty.")

    # Validate options
    options = {
        "A": option_a,
        "B": option_b,
        "C": option_c,
        "D": option_d
    }

    for label, option_text in options.items():
        if not option_text or not option_text.strip():
            raise ValueError(f"Option {label} cannot be empty.")

    # Validate correct answer
    correct_answer = correct_answer.strip().upper()

    if correct_answer not in ("A", "B", "C", "D"):
        raise ValueError("Correct answer must be A, B, C, or D.")

    # Store question using database.py
    question_id = database.add_question(
        question_text.strip(),
        option_a.strip(),
        option_b.strip(),
        option_c.strip(),
        option_d.strip(),
        correct_answer
    )

    return question_id


def get_all_questions():
    """Get all questions from the database."""

    return database.get_questions()


def get_question_by_id(question_id):
    """Get a specific question using its ID."""

    question = database.get_question_by_id(question_id)

    if question is None:
        raise ValueError("Question not found.")

    return question


def activate_question(question_id):
    """Activate a question for students to answer."""

    success = database.activate_question(question_id)

    if not success:
        raise ValueError("Question not found.")

    return True


def get_active_question():
    """Get the currently active question."""

    return database.get_active_question()


def deactivate_question():
    """Deactivate the currently active question."""

    active_question = database.get_active_question()

    if active_question is None:
        return False

    with database.get_connection() as connection:
        connection.execute("""
            UPDATE questions
            SET is_active = 0
            WHERE is_active = 1
        """)

    return True