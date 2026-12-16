"use strict";

(() => {
    const form = document.getElementById("testForm");
    if (!form) return;
    const byId = id => document.getElementById(id);
    const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
    let activeTestId = null;
    let questionMap = new Map();
    let activeQuestion = null;

    async function api(url, options = {}) {
        const response = await fetch(url, {
            ...options,
            headers: {
                ...(options.body ? { "Content-Type": "application/json" } : {}),
                ...options.headers
            }
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || data.message || "Request failed.");
        return data;
    }

    function message(id, text, type = "success") {
        const target = byId(id);
        target.textContent = text;
        target.className = text ? `message ${type}` : "message";
    }

    async function loadSetup() {
        const [classes, questions, tests, current] = await Promise.all([
            api("/api/classes"),
            api("/api/questions"),
            api("/api/tests"),
            api("/api/active-question")
        ]);
        byId("testClass").innerHTML = '<option value="">Choose a class</option>' +
            classes.map(item => `<option value="${Number(item.id)}">${escapeHtml(item.class_name)} — ${escapeHtml(item.section)} (${escapeHtml(item.academic_year)})</option>`).join("");
        const requestedClassId = Number(new URLSearchParams(location.search).get("class_id"));
        if (classes.some(item => Number(item.id) === requestedClassId)) {
            byId("testClass").value = String(requestedClassId);
        }
        questionMap = new Map(questions.map(question => [Number(question.id), question]));
        byId("questionBank").innerHTML = questions.length ? questions.map(question => `
            <label class="question-choice">
                <input type="checkbox" name="question_id" value="${Number(question.id)}">
                <span><strong>${escapeHtml(question.question_text)}</strong><small>${escapeHtml(question.option_a)} · ${escapeHtml(question.option_b)} · ${escapeHtml(question.option_c)} · ${escapeHtml(question.option_d)}</small></span>
                <span class="usage-count">${Number(question.test_count) || 0} tests</span>
            </label>`).join("") : '<p class="empty-state">Create questions in the question bank before building a test.</p>';
        updateSelectionCount();
        renderTests(tests);
        if (current.test) {
            activeTestId = Number(current.test.id);
            await loadActiveTest(current.test);
        }
    }

    
function updateSelectionCount() {
    const checkboxes = [
        ...document.querySelectorAll('input[name="question_id"]')
    ];

    const selected = checkboxes.filter(input => input.checked).length;

    byId("questionSelectionCount").textContent = `${selected} selected`;

    const selectAllButton = byId("selectAllQuestions");

    if (selectAllButton) {
        selectAllButton.textContent =
            checkboxes.length > 0 && selected === checkboxes.length
                ? "Deselect All"
                : "Select All";
    }
}

byId("questionBank").addEventListener("change", updateSelectionCount);

const selectAllButton = byId("selectAllQuestions");

if (selectAllButton) {
    selectAllButton.addEventListener("click", () => {

        const checkboxes = [
            ...document.querySelectorAll('input[name="question_id"]')
        ];

        const selectAll = checkboxes.some(input => !input.checked);

        checkboxes.forEach(input => {
            input.checked = selectAll;
        });

        updateSelectionCount();
    });
}


    function renderTests(tests) {
        byId("testTable").innerHTML = tests.length ? tests.map(test => {
            const action = test.status === "draft"
                ? `<button type="button" class="btn-small start-test" data-id="${Number(test.id)}">Start</button>`
                : test.status === "in_progress"
                    ? `<button type="button" class="btn-small open-test" data-id="${Number(test.id)}">Open session</button>`
                    : `<a class="text-link" href="/results?test_id=${Number(test.id)}">Results →</a>`;
            return `<tr>
                <td><strong>${escapeHtml(test.test_name)}</strong><small class="table-subtext">${escapeHtml(test.created_at)}</small></td>
                <td>${escapeHtml(test.class_name)} — ${escapeHtml(test.section)}</td>
                <td>${Number(test.question_count)}</td>
                <td><span class="status-badge status-${escapeHtml(test.status)}">${escapeHtml(test.status.replace("_", " "))}</span></td>
                <td>${action}</td>
            </tr>`;
        }).join("") : '<tr><td colspan="5">No tests created yet.</td></tr>';
    }

    async function loadActiveTest(test) {
        activeTestId = Number(test.id);
        byId("activeTestPanel").hidden = false;
        byId("activeTestTitle").textContent = test.test_name;
        byId("activeTestClass").textContent = `${test.class_name} — ${test.section} · ${test.academic_year}`;
        const completeTest = await api(`/api/tests/${activeTestId}/results`);
        const report = completeTest.report;
        const position = Number(test.current_position || 0);
        const question = test.question || report.questions[position - 1];
        activeQuestion = question;
        byId("questionProgress").textContent = `Question ${position} of ${report.questions.length}`;
        byId("currentQuestion").textContent = question ? question.question_text : "No active question.";
        byId("currentOptions").innerHTML = question ? ["a", "b", "c", "d"].map(letter =>
            `<span><b>${letter.toUpperCase()}</b> ${escapeHtml(question[`option_${letter}`])}</span>`
        ).join("") : "";
        byId("nextQuestion").disabled = position >= report.questions.length;
        byId("nextQuestion").textContent = position >= report.questions.length
            ? "Final question"
            : "Review complete — Next question";
        const questionIndex = position - 1;
        const currentAnswers = report.students.map(student => ({
            student,
            answer: student.answers[questionIndex]
        }));
        const answered = currentAnswers.filter(item => item.answer && item.answer.status !== "unanswered").length;
        const correct = currentAnswers.filter(item => item.answer && item.answer.status === "correct").length;
        byId("testRosterCount").textContent = report.students.length;
        byId("testResponseCount").textContent = answered;
        byId("testCorrectCount").textContent = correct;
        byId("testUnansweredCount").textContent = report.students.length - answered;
        byId("questionResponseTable").innerHTML = currentAnswers.length ? currentAnswers.map(item => {
            const response = item.answer || {};
            const label = response.status === "correct"
                ? '<span class="result-correct">Correct</span>'
                : response.status === "wrong"
                    ? '<span class="result-wrong">Wrong</span>'
                    : '<span class="text-muted">Not answered</span>';
            return `<tr><td>${escapeHtml(item.student.student_code)}</td><td>${escapeHtml(item.student.student_name)}</td><td>${escapeHtml(response.answer || "—")}</td><td>${label}</td></tr>`;
        }).join("") : '<tr><td colspan="4">No students in the test roster.</td></tr>';
    }

    form.addEventListener("submit", async event => {
        event.preventDefault();
        const questionIds = [...document.querySelectorAll('input[name="question_id"]:checked')]
            .map(input => Number(input.value));
        if (!questionIds.length) {
            message("testMessage", "Select at least one question.", "error");
            return;
        }
        try {
            const result = await api("/api/tests", {
                method: "POST",
                body: JSON.stringify({
                    class_id: Number(byId("testClass").value),
                    test_name: byId("testName").value.trim(),
                    question_ids: questionIds
                })
            });
            form.reset();
            updateSelectionCount();
            message("testMessage", `Test “${result.test.test_name}” saved with ${result.test.questions.length} questions.`);
            await loadSetup();
        } catch (error) {
            message("testMessage", error.message, "error");
        }
    });

    byId("testTable").addEventListener("click", async event => {
        const button = event.target.closest("button[data-id]");
        if (!button) return;
        const id = Number(button.dataset.id);
        try {
            if (button.classList.contains("start-test")) {
                const result = await api(`/api/tests/${id}/start`, { method: "POST" });
                activeTestId = id;
                await loadActiveTest(result.test);
                message("workflowMessage", "Test started. The first question is active; use Next question to progress manually.");
                await loadSetup();
                byId("activeTestPanel").scrollIntoView({ behavior: "smooth" });
            } else {
                const current = await api("/api/active-question");
                if (!current.test || Number(current.test.id) !== id) {
                    throw new Error("This test is not the active session.");
                }
                await loadActiveTest(current.test);
            }
        } catch (error) {
            message("testMessage", error.message, "error");
        }
    });

    byId("nextQuestion").addEventListener("click", async () => {
        if (!activeTestId || !window.confirm("Move to the next question? The current question's responses are saved.")) return;
        try {
            const result = await api(`/api/tests/${activeTestId}/next`, { method: "POST" });
            await loadActiveTest(result.test);
            message("workflowMessage", "Next question is active. The previous question's results remain saved.");
        } catch (error) {
            message("workflowMessage", error.message, "error");
        }
    });

    byId("finishTest").addEventListener("click", async () => {
        if (!activeTestId || !window.confirm("Finish this test? No further responses will be accepted.")) return;
        const finishedId = activeTestId;
        try {
            const result = await api(`/api/tests/${finishedId}/finish`, { method: "POST" });
            activeTestId = null;
            byId("activeTestPanel").hidden = true;
            const summary = result.report.summary;
            message(
                "testMessage",
                `Test finished. ${summary.total_students} students · ${summary.class_accuracy}% class accuracy · ${summary.total_correct} correct · ${summary.total_wrong} wrong · ${summary.total_unanswered} unanswered.`
            );
            const link = document.createElement("a");
            link.className = "text-link";
            link.href = `/results?test_id=${finishedId}`;
            link.textContent = " View completed report →";
            byId("testMessage").appendChild(link);
            await loadSetup();
        } catch (error) {
            message("workflowMessage", error.message, "error");
        }
    });

    async function refreshLiveSession() {
        if (!activeTestId) return;
        try {
            const current = await api("/api/active-question");
            if (current.test && Number(current.test.id) === activeTestId) {
                await loadActiveTest(current.test);
            }
        } catch (error) {
            message("workflowMessage", error.message, "error");
        }
    }

    loadSetup().catch(error => message("testMessage", error.message, "error"));
    window.setInterval(refreshLiveSession, 2500);
})();
