"""
RotQR Response Processor

Processes scanned QR tokens and decoded answers.
Checks student identity, active question,
and duplicate submissions.
"""

import logging
import re

import database

logger = logging.getLogger(__name__)


def process_response(student_token, answer, identifier_type="token"):
    """
    Process one scanned student response.

    Parameters:
        student_token: QR identifier decoded from the student's card.
        answer: Answer decoded from card orientation (A/B/C/D).
        identifier_type: "token" for legacy cards or "student_id" for new cards.

    Returns:
        Dictionary containing the response status and message.
    """

    # 1. Validate QR token
    if not isinstance(student_token, str) or not student_token.strip():
        return {
            "success": False,
            "status": "invalid_qr",
            "message": "QR token is empty."
        }

    student_token = student_token.strip()

    # 2. Validate decoded answer
    if not answer or not answer.strip():
        return {
            "success": False,
            "status": "invalid_answer",
            "message": "Answer could not be decoded."
        }

    answer = answer.strip().upper()

    if answer not in ("A", "B", "C", "D"):
        return {
            "success": False,
            "status": "invalid_answer",
            "message": "Answer must be A, B, C, or D."
        }

    # 3. Resolve the identifier without allowing new IDs to collide with legacy tokens.
    if identifier_type == "student_id":
        if not re.fullmatch(r"S\d{3,19}", student_token):
            return {
                "success": False,
                "status": "invalid_qr",
                "message": "Student QR identifier is invalid."
            }
        database_id = int(student_token[1:])
        if not 0 < database_id <= 9223372036854775807:
            return {
                "success": False,
                "status": "invalid_qr",
                "message": "Student QR identifier is invalid."
            }
        student = database.get_student_by_id(database_id)
    elif identifier_type == "token":
        student = database.get_student_by_token(student_token)
    else:
        return {
            "success": False,
            "status": "invalid_qr",
            "message": "Student QR identifier type is invalid."
        }

    if student is None:
        return {
            "success": False,
            "status": "unknown_student",
            "message": "Student QR code is not registered."
        }

    student_id = student["id"]

    # 4. Check whether a question is active
    question = database.get_active_question()

    if question is None:
        return {
            "success": False,
            "status": "no_active_question",
            "message": "There is no active question."
        }

    active_test = database.get_active_test()
    test_id = None
    if active_test is not None:
        test_question = active_test.get("question")
        if not test_question or test_question["id"] != question["id"]:
            return {
                "success": False,
                "status": "no_active_question",
                "message": "The active question does not belong to the running test."
            }
        if not database.is_test_student(active_test["id"], student_id):
            return {
                "success": False,
                "status": "wrong_class",
                "message": "Student is not in the active test's roster."
            }
        test_id = active_test["id"]

    question_id = question["id"]

    # 5. Prevent duplicate response
    if test_id is None:
        previous_response = database.get_student_response(
            student_id,
            question_id
        )
    else:
        previous_response = database.get_student_response(
            student_id,
            question_id,
            test_id
        )

    if previous_response is not None:
        return {
            "success": False,
            "status": "duplicate",
            "message": "Student has already answered this question.",
            "student_id": student_id,
            "student_name": student["student_name"],
            "question_id": question_id
        }

    # 6. Save response and calculate correctness
    if test_id is None:
        saved = database.save_response(
            student_id,
            question_id,
            answer
        )
    else:
        saved = database.save_response(
            student_id,
            question_id,
            answer,
            test_id=test_id
        )

    if not saved:
        # Another scan may have saved the answer at the same time.
        return {
            "success": False,
            "status": "duplicate",
            "message": "Response was already recorded.",
            "student_id": student_id,
            "student_name": student["student_name"],
            "question_id": question_id
        }

    # 7. Retrieve the saved response
    if test_id is None:
        response = database.get_student_response(
            student_id,
            question_id
        )
    else:
        response = database.get_student_response(
            student_id,
            question_id,
            test_id
        )

    return {
        "success": True,
        "status": "recorded",
        "message": "Response recorded successfully.",
        "student_id": student_id,
        "student_name": student["student_name"],
        "question_id": question_id,
        "answer": answer,
        "is_correct": bool(response["is_correct"])
    }


def process_multiple_responses(scanned_cards):
    """
    Process multiple cards detected during one camera frame.

    scanned_cards should be a list of dictionaries:
    [
        {"student_token": "ROTQR:token1", "answer": "A"},
        {"student_token": "ROTQR:token2", "answer": "C"}
    ]

    Returns the result for each scanned card.
    """

    results = []

    for index, card in enumerate(scanned_cards):
        if not isinstance(card, dict):
            results.append({
                "success": False,
                "status": "invalid_qr",
                "message": "Scanned card data is invalid."
            })
            continue

        student_token = card.get("student_token")
        identifier_type = card.get("identifier_type", "token")
        answer = card.get("answer")

        try:
            result = process_response(
                student_token,
                answer,
                identifier_type=identifier_type
            )
        except Exception as error:
            logger.exception("Failed to process scanned card %s", index + 1)
            result = {
                "success": False,
                "status": "error",
                "message": str(error)
            }

        results.append(result)

    return results