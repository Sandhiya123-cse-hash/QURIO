"use strict";

(() => {
    const table = document.getElementById("questionBankTable");
    if (!table) return;

    const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
    let questionsById = new Map();

    async function refreshQuestionBank() {
        try {
            const response = await fetch("/api/questions");
            const questions = await response.json();
            if (!response.ok) throw new Error(questions.error || "Unable to load questions.");
            questionsById = new Map(questions.map(question => [Number(question.id), question]));
            document.getElementById("questionCount").textContent =
                `${questions.length} question${questions.length === 1 ? "" : "s"}`;
            table.innerHTML = questions.length ? questions.map(question => `
                <tr>
                    <td>${escapeHtml(question.question_text)}</td>
                    <td class="option-summary">A. ${escapeHtml(question.option_a)}<br>B. ${escapeHtml(question.option_b)}<br>C. ${escapeHtml(question.option_c)}<br>D. ${escapeHtml(question.option_d)}</td>
                    <td><span class="answer-chip">${escapeHtml(question.correct_answer)}</span></td>
                    <td>${Number(question.test_count) || 0} test(s)</td>
                    <td class="table-actions">
                        <button type="button" class="btn-small edit-question" data-id="${Number(question.id)}">Edit</button>
                        <button type="button" class="btn-small btn-small-danger delete-question" data-id="${Number(question.id)}">Delete</button>
                    </td>
                </tr>`).join("") :
                '<tr><td colspan="5">No questions saved yet. Create one above.</td></tr>';
        } catch (error) {
            table.innerHTML = `<tr><td colspan="5">${escapeHtml(error.message)}</td></tr>`;
        }
    }

    window.refreshQuestionBank = refreshQuestionBank;
    table.addEventListener("click", async event => {
        const button = event.target.closest("button[data-id]");
        if (!button) return;
        const id = Number(button.dataset.id);
        const question = questionsById.get(id);
        if (button.classList.contains("edit-question") && question) {
            window.beginQuestionEdit(question);
        } else if (button.classList.contains("delete-question") &&
                   window.confirm("Delete this question? Questions already used by a test cannot be deleted.")) {
            try {
                const response = await fetch(`/api/questions/${id}`, { method: "DELETE" });
                const data = await response.json();
                if (!response.ok) throw new Error(data.error || "Unable to delete question.");
                await refreshQuestionBank();
            } catch (error) {
                window.alert(error.message);
            }
        }
    });

    document.addEventListener("DOMContentLoaded", refreshQuestionBank);
})();
