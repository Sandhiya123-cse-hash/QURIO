"use strict";

(() => {
    const picker = document.getElementById("reportTest");
    if (!picker) return;
    const byId = id => document.getElementById(id);
    const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);

    async function api(url) {
        const response = await fetch(url);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Unable to load report.");
        return data;
    }

    function showMessage(text, type = "error") {
        const element = byId("reportMessage");
        element.textContent = text;
        element.className = text ? `message ${type}` : "message";
    }

    function displayReport(report) {
        const summary = report.summary;
        byId("reportContent").hidden = false;
        byId("reportClass").textContent =
            `${report.class_name} — ${report.section} · ${report.academic_year}`;
        byId("reportTitle").textContent = report.test_name;
        byId("reportDate").textContent =
            `PLICKERS-2.0 · ${report.completed_at || report.started_at || "Test date unavailable"}`;
        byId("reportStudents").textContent = summary.total_students;
        byId("reportAverage").textContent = summary.average_score;
        byId("reportHighest").textContent = summary.highest_score;
        byId("reportAccuracy").textContent = `${summary.class_accuracy}%`;
        byId("reportTotals").textContent =
            `${summary.total_correct} / ${summary.total_wrong} / ${summary.total_unanswered}`;
        byId("downloadPdf").href = `/reports/${Number(report.id)}.pdf`;
        byId("downloadExcel").href = `/reports/${Number(report.id)}.xlsx`;
        byId("reportHead").innerHTML = `<tr>
            <th>Student code</th><th>Student name</th>
            ${report.questions.map(question => `<th>Q${Number(question.position)}</th>`).join("")}
            <th>Correct</th><th>Wrong</th><th>Unanswered</th><th>Score</th>
        </tr>`;
        byId("reportRows").innerHTML = report.students.length ? report.students.map(student => `
            <tr>
                <td>${escapeHtml(student.student_code)}</td>
                <td>${escapeHtml(student.student_name)}</td>
                ${student.answers.map(answer => {
                    if (answer.status === "correct") return '<td class="result-correct" aria-label="Correct">✓</td>';
                    if (answer.status === "wrong") return '<td class="result-wrong" aria-label="Wrong">✗</td>';
                    return '<td class="text-muted" aria-label="Unanswered">—</td>';
                }).join("")}
                <td><strong>${Number(student.correct)}</strong></td>
                <td>${Number(student.wrong)}</td>
                <td>${Number(student.unanswered)}</td>
                <td><strong>${escapeHtml(student.score)}</strong></td>
            </tr>`).join("") :
            `<tr><td colspan="${report.questions.length + 6}">No roster snapshot is available for this test.</td></tr>`;
    }

    async function loadReport(testId) {
        byId("reportContent").hidden = true;
        showMessage("");
        if (!testId) return;
        try {
            const result = await api(`/api/tests/${Number(testId)}/results`);
            if (result.report.status !== "completed") {
                throw new Error("This report becomes downloadable when the test is finished.");
            }
            displayReport(result.report);
        } catch (error) {
            showMessage(error.message);
        }
    }

    async function initialize() {
        try {
            const tests = await api("/api/tests");
            const completed = tests.filter(test => test.status === "completed");
            picker.innerHTML = '<option value="">Choose a completed test</option>' +
                completed.map(test =>
                    `<option value="${Number(test.id)}">${escapeHtml(test.test_name)} — ${escapeHtml(test.class_name)} ${escapeHtml(test.section)}</option>`
                ).join("");
            const requestedId = new URLSearchParams(location.search).get("test_id");
            if (requestedId && completed.some(test => Number(test.id) === Number(requestedId))) {
                picker.value = requestedId;
                await loadReport(requestedId);
            }
            if (!completed.length) {
                showMessage("No completed tests yet. Finish a test to view and download its report.", "info");
            }
        } catch (error) {
            showMessage(error.message);
        }
    }

    picker.addEventListener("change", () => {
        const id = picker.value;
        history.replaceState(null, "", id ? `/results?test_id=${encodeURIComponent(id)}` : "/results");
        loadReport(id);
    });
    initialize();
})();
