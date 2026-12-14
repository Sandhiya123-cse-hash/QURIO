"use strict";

(() => {
    const table = document.getElementById("recentTests");
    if (!table) return;
    const byId = id => document.getElementById(id);
    const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);

    async function api(url) {
        const response = await fetch(url);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Unable to load dashboard.");
        return data;
    }

    async function loadDashboard() {
        try {
            const data = await api("/api/dashboard");
            byId("dashClasses").textContent = data.counts.classes;
            byId("dashStudents").textContent = data.counts.students;
            byId("dashQuestions").textContent = data.counts.questions;
            byId("dashTests").textContent = data.counts.tests;
            table.innerHTML = data.recent_tests.length ? data.recent_tests.map(test => {
                const summary = test.summary;
                const score = summary
                    ? `${summary.average_score} avg · ${summary.class_accuracy}% accuracy`
                    : "—";
                return `<tr>
                    <td><strong>${escapeHtml(test.test_name)}</strong><small class="table-subtext">${escapeHtml(test.created_at)}</small></td>
                    <td>${escapeHtml(test.class_name)} — ${escapeHtml(test.section)}</td>
                    <td><span class="status-badge status-${escapeHtml(test.status)}">${escapeHtml(test.status.replace("_", " "))}</span></td>
                    <td>${escapeHtml(score)}</td>
                </tr>`;
            }).join("") : '<tr><td colspan="4">No tests have been created yet.</td></tr>';
        } catch (error) {
            byId("dashboardMessage").textContent = error.message;
            byId("dashboardMessage").className = "message error";
        }
    }

    async function loadLiveSession() {
        try {
            const current = await api("/api/active-question");
            if (!current.test || !current.question) {
                byId("liveHeading").textContent = "No test is in progress";
                byId("liveQuestion").textContent =
                    "Start a test to display its current question and response progress here.";
                ["liveStudents", "liveResponses", "liveCorrect", "liveUnanswered"]
                    .forEach(id => byId(id).textContent = "0");
                return;
            }
            byId("liveHeading").textContent =
                `${current.test.test_name} · ${current.test.class_name} — ${current.test.section}`;
            byId("liveQuestion").textContent =
                `Question ${current.test.current_position}: ${current.question.question_text}`;
            const result = await api(`/api/tests/${current.test.id}/results`);
            const report = result.report;
            const answers = report.students.map(student =>
                student.answers[current.test.current_position - 1]
            );
            byId("liveStudents").textContent = report.students.length;
            byId("liveResponses").textContent = answers.filter(answer =>
                answer && answer.status !== "unanswered"
            ).length;
            byId("liveCorrect").textContent = answers.filter(answer =>
                answer && answer.status === "correct"
            ).length;
            byId("liveUnanswered").textContent = answers.filter(answer =>
                !answer || answer.status === "unanswered"
            ).length;
        } catch (error) {
            byId("dashboardMessage").textContent = error.message;
            byId("dashboardMessage").className = "message error";
        }
    }

    async function refresh() {
        await Promise.all([loadDashboard(), loadLiveSession()]);
    }
    refresh();
    window.setInterval(refresh, 3000);
})();
