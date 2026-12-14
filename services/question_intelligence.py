
import sqlite3
import database


MIN_RESPONSES_FOR_DIFFICULTY = 5


def analyze_all_questions():
    """
    Analyse legacy responses and responses from completed tests.
    Does not modify the database.
    """

    with database.get_connection() as connection:
        connection.row_factory = sqlite3.Row

        rows = connection.execute("""
            SELECT
                q.id AS question_id,
                q.question_text,
                q.correct_answer,

                (
                    SELECT COUNT(DISTINCT tq.test_id)
                    FROM test_questions tq
                    JOIN tests t ON t.id = tq.test_id
                    WHERE tq.question_id = q.id
                    AND t.status = 'completed'
                ) AS completed_test_count,

                COUNT(r.id) AS total_responses,

                SUM(
                    CASE WHEN r.is_correct = 1 THEN 1 ELSE 0 END
                ) AS correct_count,

                SUM(
                    CASE WHEN r.is_correct = 0 THEN 1 ELSE 0 END
                ) AS incorrect_count,

                SUM(CASE WHEN r.answer = 'A' THEN 1 ELSE 0 END)
                    AS option_a_count,

                SUM(CASE WHEN r.answer = 'B' THEN 1 ELSE 0 END)
                    AS option_b_count,

                SUM(CASE WHEN r.answer = 'C' THEN 1 ELSE 0 END)
                    AS option_c_count,

                SUM(CASE WHEN r.answer = 'D' THEN 1 ELSE 0 END)
                    AS option_d_count

            FROM questions q

            LEFT JOIN responses r
                ON r.question_id = q.id
                AND (
                    r.test_id IS NULL
                    OR EXISTS (
                        SELECT 1
                        FROM tests t
                        WHERE t.id = r.test_id
                        AND t.status = 'completed'
                    )
                )

            GROUP BY q.id
            ORDER BY q.id DESC
        """).fetchall()

    analytics = []

    for row in rows:
        total = row["total_responses"] or 0
        correct = row["correct_count"] or 0
        incorrect = row["incorrect_count"] or 0

        accuracy = (
            round((correct / total) * 100, 2)
            if total else 0
        )

        if total < MIN_RESPONSES_FOR_DIFFICULTY:
            difficulty = "Not enough data"
        elif accuracy >= 80:
            difficulty = "Easy"
        elif accuracy >= 50:
            difficulty = "Medium"
        else:
            difficulty = "Hard"

        option_counts = {
            "A": row["option_a_count"] or 0,
            "B": row["option_b_count"] or 0,
            "C": row["option_c_count"] or 0,
            "D": row["option_d_count"] or 0
        }

        wrong_options = {
            option: count
            for option, count in option_counts.items()
            if option != row["correct_answer"]
        }

        most_common_wrong_option = None
        most_common_wrong_option_count = 0

        if incorrect > 0:
            most_common_wrong_option_count = max(
                wrong_options.values()
            )

            if most_common_wrong_option_count > 0:
                most_common_wrong_option = next(
                    option
                    for option, count in wrong_options.items()
                    if count == most_common_wrong_option_count
                )

        analytics.append({
            "question_id": row["question_id"],
            "question_text": row["question_text"],
            "completed_test_count": row["completed_test_count"],
            "total_responses": total,
            "correct": correct,
            "incorrect": incorrect,
            "accuracy_percentage": accuracy,
            "difficulty": difficulty,
            "option_distribution": option_counts,
            "most_common_wrong_option": most_common_wrong_option,
            "most_common_wrong_option_count":
                most_common_wrong_option_count
        })

    return analytics
