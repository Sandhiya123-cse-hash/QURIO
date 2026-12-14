from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import database
from config import OUTPUT_DIR


PAGE_WIDTH = 1754
PAGE_HEIGHT = 1240
PAGE_MARGIN = 48
ROW_HEIGHT = 34
MAX_QUESTIONS_PER_PAGE = 20
MAX_STUDENTS_PER_PAGE = 25


def _font(size, bold=False):
    candidates = (
        ("arialbd.ttf", "Arial Bold.ttf") if bold else ("arial.ttf",)
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_text(draw, text, font, max_width):
    text = str(text or "")
    if draw.textbbox((0, 0), text, font=font)[2] <= max_width:
        return text
    while text and draw.textbbox(
        (0, 0), text + "...", font=font
    )[2] > max_width:
        text = text[:-1]
    return text + "..."


def _report_data(test_id):
    report = database.get_test_report(test_id)
    if report["status"] != "completed":
        raise ValueError("Reports are available after the test is completed.")
    return report


def generate_pdf_report(test_id):
    report = _report_data(test_id)
    questions = report["questions"]
    students = report["students"]
    summary = report["summary"]
    question_groups = [
        questions[index:index + MAX_QUESTIONS_PER_PAGE]
        for index in range(0, len(questions), MAX_QUESTIONS_PER_PAGE)
    ]
    student_groups = [
        students[index:index + MAX_STUDENTS_PER_PAGE]
        for index in range(0, len(students), MAX_STUDENTS_PER_PAGE)
    ] or [[]]
    pages = []
    title_font = _font(32, bold=True)
    body_font = _font(18)
    header_font = _font(15, bold=True)
    metric_font = _font(18, bold=True)

    for student_group in student_groups:
        for question_group in question_groups:
            page = Image.new("RGB", (PAGE_WIDTH, PAGE_HEIGHT), "white")
            draw = ImageDraw.Draw(page)
            draw.text(
                (PAGE_MARGIN, 38),
                "PLICKERS-2.0 | Student Results",
                fill="#17243a",
                font=title_font
            )
            draw.text(
                (PAGE_MARGIN, 88),
                f"{report['class_name']} - {report['section']} | "
                f"{report['test_name']} | "
                f"Date: {report.get('completed_at') or report.get('started_at') or 'N/A'}",
                fill="#4d5b70",
                font=body_font
            )
            metrics = (
                f"Students {summary['total_students']}   "
                f"Average {summary['average_score']}   "
                f"Highest {summary['highest_score']}   "
                f"Accuracy {summary['class_accuracy']}%   "
                f"Correct {summary['total_correct']}   "
                f"Wrong {summary['total_wrong']}   "
                f"Unanswered {summary['total_unanswered']}"
            )
            draw.text(
                (PAGE_MARGIN, 126),
                metrics,
                fill="#26354b",
                font=metric_font
            )

            code_width = 140
            name_width = 230
            correct_width = 90
            wrong_width = 80
            unanswered_width = 110
            score_width = 92
            fixed_width = (
                code_width + name_width + correct_width + wrong_width
                + unanswered_width + score_width
            )
            available_width = PAGE_WIDTH - 2 * PAGE_MARGIN - fixed_width
            question_width = max(
                40,
                available_width // max(1, len(question_group))
            )
            widths = (
                [code_width, name_width]
                + [question_width] * len(question_group)
                + [correct_width, wrong_width, unanswered_width, score_width]
            )
            labels = (
                ["Student code", "Student name"]
                + [f"Q{question['position']}" for question in question_group]
                + ["Correct", "Wrong", "Unanswered", "Score"]
            )
            x_positions = [PAGE_MARGIN]
            for width in widths[:-1]:
                x_positions.append(x_positions[-1] + width)

            top = 178
            draw.rectangle(
                (PAGE_MARGIN, top, PAGE_WIDTH - PAGE_MARGIN, top + 44),
                fill="#eaf0fb"
            )
            for x, width, label in zip(x_positions, widths, labels):
                draw.text(
                    (x + 5, top + 12),
                    _fit_text(draw, label, header_font, width - 10),
                    fill="#33435a",
                    font=header_font
                )

            for row_index, student in enumerate(student_group):
                y = top + 44 + row_index * ROW_HEIGHT
                if row_index % 2:
                    draw.rectangle(
                        (PAGE_MARGIN, y, PAGE_WIDTH - PAGE_MARGIN, y + ROW_HEIGHT),
                        fill="#f7f9fc"
                    )
                values = [
                    student["student_code"],
                    student["student_name"]
                ]
                values.extend(
                    student["answers"][question["position"] - 1]["status"]
                    for question in question_group
                )
                values.extend([
                    student["correct"],
                    student["wrong"],
                    student["unanswered"],
                    student["score"]
                ])
                for column, (x, width, value) in enumerate(
                    zip(x_positions, widths, values)
                ):
                    if 2 <= column < 2 + len(question_group):
                        center_x = x + width // 2
                        center_y = y + ROW_HEIGHT // 2
                        if value == "correct":
                            draw.line(
                                (center_x - 8, center_y, center_x - 2, center_y + 6),
                                fill="#198754",
                                width=4
                            )
                            draw.line(
                                (center_x - 2, center_y + 6, center_x + 10, center_y - 8),
                                fill="#198754",
                                width=4
                            )
                        elif value == "wrong":
                            draw.line(
                                (center_x - 7, center_y - 7, center_x + 7, center_y + 7),
                                fill="#dc3545",
                                width=4
                            )
                            draw.line(
                                (center_x + 7, center_y - 7, center_x - 7, center_y + 7),
                                fill="#dc3545",
                                width=4
                            )
                        else:
                            draw.text(
                                (center_x - 4, center_y - 10),
                                "-",
                                fill="#697386",
                                font=body_font
                            )
                        continue
                    draw.text(
                        (x + 5, y + 8),
                        _fit_text(draw, value, body_font, width - 10),
                        fill="#202536",
                        font=body_font
                    )
                draw.line(
                    (PAGE_MARGIN, y + ROW_HEIGHT, PAGE_WIDTH - PAGE_MARGIN, y + ROW_HEIGHT),
                    fill="#e1e5ee",
                    width=1
                )

            draw.text(
                (PAGE_MARGIN, PAGE_HEIGHT - 45),
                "PLICKERS-2.0",
                fill="#697386",
                font=body_font
            )
            pages.append(page)

    output_path = Path(OUTPUT_DIR) / "reports" / f"test_{test_id}_report.pdf"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pages[0].save(
        output_path,
        format="PDF",
        resolution=150,
        save_all=True,
        append_images=pages[1:]
    )
    return output_path


def generate_excel_report(test_id):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    report = _report_data(test_id)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Student Results"
    headers = (
        ["Student Code", "Student Name"]
        + [f"Q{question['position']}" for question in report["questions"]]
        + ["Correct", "Wrong", "Unanswered", "Score"]
    )
    worksheet.append(headers)
    for student in report["students"]:
        results = [
            "✓" if answer["status"] == "correct"
            else "✗" if answer["status"] == "wrong"
            else "—"
            for answer in student["answers"]
        ]
        worksheet.append([
            student["student_code"],
            student["student_name"],
            *results,
            student["correct"],
            student["wrong"],
            student["unanswered"],
            student["score"]
        ])
    for cell in worksheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="3157D5")
    worksheet.freeze_panes = "C2"
    worksheet.auto_filter.ref = worksheet.dimensions
    worksheet.column_dimensions["A"].width = 18
    worksheet.column_dimensions["B"].width = 28
    for column in range(3, len(headers) + 1):
        worksheet.column_dimensions[
            worksheet.cell(row=1, column=column).column_letter
        ].width = 14

    summary_sheet = workbook.create_sheet("Summary")
    summary_sheet.append(["PLICKERS-2.0 Report", ""])
    summary_sheet.append(["Class", f"{report['class_name']} - {report['section']}"])
    summary_sheet.append(["Academic year", report["academic_year"]])
    summary_sheet.append(["Test", report["test_name"]])
    summary_sheet.append(["Test date", report.get("completed_at") or report.get("started_at")])
    for key, label in (
        ("total_students", "Total students"),
        ("average_score", "Average score"),
        ("highest_score", "Highest score"),
        ("class_accuracy", "Class accuracy (%)"),
        ("total_correct", "Total correct answers"),
        ("total_wrong", "Total wrong answers"),
        ("total_unanswered", "Total unanswered responses")
    ):
        summary_sheet.append([label, report["summary"][key]])
    summary_sheet.column_dimensions["A"].width = 28
    summary_sheet.column_dimensions["B"].width = 40

    output_path = Path(OUTPUT_DIR) / "reports" / f"test_{test_id}_report.xlsx"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path


def delete_test_reports(test_ids):
    reports_directory = Path(OUTPUT_DIR) / "reports"
    deleted_paths = []
    for test_id in sorted({int(test_id) for test_id in test_ids}):
        for extension in ("pdf", "xlsx"):
            path = reports_directory / f"test_{test_id}_report.{extension}"
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            deleted_paths.append(path)
    return deleted_paths
