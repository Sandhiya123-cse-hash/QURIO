
"use strict";

(() => {
    const form = document.getElementById("testForm");
    if (!form) return;

    const byId = id => document.getElementById(id);

    const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[char]);

    let classes = [];
    let selectedTest = null;
    let activeTestId = null;
    let creatingTest = false;
    let savingQuestion = false;

    async function api(url, options = {}) {
        const response = await fetch(url, {
            ...options,
            headers: {
                ...(options.body ? { "Content-Type": "application/json" } : {}),
                ...options.headers
            }
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.error || data.message || "Request failed.");
        }

        return data;
    }

    function showMessage(id, text, type = "success") {
        const target = byId(id);
        if (!target) return;

        target.textContent = text;
        target.className = text ? `message ${type}` : "message";
    }

    function currentStatus(test) {
        if (test.kind !== "draft" && test.status === "draft") {
            return "assigned";
        }
        return test.status;
    }

    function setSelectedTest(test, preservePendingClass = false) {
        const pendingClassId = preservePendingClass
            ? byId("testClass").value
            : "";

        selectedTest = test;

        activeTestId = test &&
            test.kind !== "draft" &&
            test.status === "in_progress"
                ? Number(test.id)
                : null;

        byId("testName").value = test ? test.test_name : "";
        byId("testName").readOnly = Boolean(test && test.kind !== "draft");

        byId("createTestButton").hidden = Boolean(test);
        byId("createTestButton").disabled = Boolean(test) || creatingTest;
        byId("newTestButton").hidden = !test;

        byId("selectedTestName").textContent = test
            ? `Working on: ${test.test_name}`
            : "";

        byId("testClass").innerHTML =
            '<option value="">Choose an assigned class</option>' +
            classes.map(item => `
                <option value="${Number(item.id)}">
                    ${escapeHtml(item.class_name)} —
                    Section ${escapeHtml(item.section)}
                    (${escapeHtml(item.academic_year)})
                </option>
            `).join("");

        const selectedClassId = test && test.class_id !== null
            ? String(test.class_id)
            : pendingClassId;

        byId("testClass").value = selectedClassId;

        byId("activeTestPanel").hidden =
            !test || test.status !== "in_progress";

        renderTestQuestions();
        updateWorkflow();

        window.dispatchEvent(new CustomEvent("qurio-test-selected", {
            detail: {
                draftId: test && test.kind === "draft"
                    ? String(test.id)
                    : null
            }
        }));
    }

    function updateWorkflow() {
        const test = selectedTest;
        const hasTest = Boolean(test);
        const isUnassignedDraft = hasTest && test.kind === "draft";
        const hasClass = hasTest &&
            test.kind !== "draft" &&
            test.class_id !== null;

        const isCompleted = hasTest && test.status === "completed";
        const questionCount = test ? test.questions.length : 0;

        const selectedClass = classes.find(item =>
            Number(item.id) === Number(byId("testClass").value)
        );

        byId("workflowStep2").classList.toggle("is-locked", !hasTest);
        byId("workflowStep2").setAttribute("aria-disabled", String(!hasTest));

        byId("questionEditorFieldset").disabled = !isUnassignedDraft;

        byId("workflowStep3").classList.toggle("is-locked", !hasTest);
        byId("workflowStep3").setAttribute("aria-disabled", String(!hasTest));

        byId("testClass").disabled = !isUnassignedDraft;

        byId("workflowStep4").classList.toggle(
            "is-locked",
            !isUnassignedDraft
        );

        byId("workflowStep4").setAttribute(
            "aria-disabled",
            String(!isUnassignedDraft)
        );

        byId("saveDraftButton").disabled = !isUnassignedDraft;

        byId("assignTestButton").disabled =
            !isUnassignedDraft || !questionCount || !selectedClass;

        byId("workflowStep5").classList.toggle("is-locked", !hasClass);
        byId("workflowStep5").setAttribute("aria-disabled", String(!hasClass));

        byId("startTestButton").disabled =
            !hasClass || test.status !== "draft";

        byId("openScannerButton").href = hasClass ? "/scanner" : "#";

        byId("openScannerButton").classList.toggle("is-disabled", !hasClass);

        byId("openScannerButton").setAttribute(
            "aria-disabled",
            String(!hasClass)
        );

        byId("workflowStep6").classList.toggle("is-locked", !isCompleted);

        byId("workflowStep6").setAttribute(
            "aria-disabled",
            String(!isCompleted)
        );

        byId("conductTestName").textContent =
            test ? test.test_name : "Not assigned";

        byId("conductTestClass").textContent = hasClass
            ? `${test.class_name} — Section ${test.section}`
            : "—";

        byId("conductQuestionCount").textContent = questionCount;

        byId("selectedClassInfo").textContent = hasClass
            ? `${test.class_name} — Section ${test.section} · ${test.academic_year}`
            : selectedClass
                ? `${selectedClass.class_name} — Section ${selectedClass.section} · ${selectedClass.academic_year}`
                : "Choose one of your assigned classes for this test.";

        const resultsLink = byId("viewResultsButton");

        resultsLink.href = isCompleted
            ? `/results?test_id=${Number(test.id)}`
            : "#";

        resultsLink.classList.toggle("is-disabled", !isCompleted);

        resultsLink.setAttribute(
            "aria-disabled",
            String(!isCompleted)
        );
    }

    function renderTestQuestions() {
        const questions = selectedTest ? selectedTest.questions : [];

        const canEdit = Boolean(
            selectedTest && selectedTest.kind === "draft"
        );

        byId("testQuestionCount").textContent =
            `${questions.length} question${questions.length === 1 ? "" : "s"}`;

        byId("testQuestionsTable").innerHTML = questions.length
            ? questions.map((question, index) => `
                <tr>
                    <td>${index + 1}</td>

                    <td>${escapeHtml(question.question_text)}</td>

                    <td class="option-summary">
                        A. ${escapeHtml(question.option_a)}<br>
                        B. ${escapeHtml(question.option_b)}<br>
                        C. ${escapeHtml(question.option_c)}<br>
                        D. ${escapeHtml(question.option_d)}
                    </td>

                    <td>
                        <span class="answer-chip">
                            ${escapeHtml(question.correct_answer)}
                        </span>
                    </td>

                    <td>${escapeHtml(sourceLabel(question.source))}</td>

                    <td>
                        ${canEdit ? `
                            <div class="workflow-question-actions">
                                <button
                                    type="button"
                                    class="btn-small edit-test-question"
                                    data-id="${Number(question.id)}">
                                    Edit
                                </button>

                                <button
                                    type="button"
                                    class="btn-small btn-small-danger delete-test-question"
                                    data-id="${Number(question.id)}">
                                    Delete
                                </button>
                            </div>
                        ` : '<span class="text-muted">Read only</span>'}
                    </td>
                </tr>
            `).join("")
            : `
                <tr>
                    <td colspan="6">
                        ${selectedTest
                            ? "No questions added yet."
                            : "Create a test to add questions."}
                    </td>
                </tr>
            `;
    }

    function sourceLabel(source) {
        if (source && source.startsWith("edited_copy:")) {
            return "Edited copy";
        }

        return ({
            shared: "Shared bank",
            manual: "Manual",
            imported: "Excel / CSV"
        })[source] || "Manual";
    }

    function renderAssessments(tests) {
        byId("testTable").innerHTML = tests.length
            ? tests.map(test => {
                const status = currentStatus(test);
                const kind = test.kind || "test";

                const canDelete =
                    kind === "draft" || Boolean(test.is_archived);

                return `
                    <tr>
                        <td>
                            <strong>${escapeHtml(test.test_name)}</strong>
                        </td>

                        <td>
                            ${test.class_id === null
                                ? '<span class="text-muted">Not assigned</span>'
                                : `${escapeHtml(test.class_name)} — ${escapeHtml(test.section)}`
                            }
                        </td>

                        <td>${Number(test.question_count)}</td>

                        <td>
                            <span class="assessment-status">
                                ${escapeHtml(status.replace("_", " "))}
                            </span>
                        </td>

                        <td>
                            <div class="assessment-actions">
                                <button
                                    type="button"
                                    class="btn-small open-assessment"
                                    data-id="${escapeHtml(test.id)}"
                                    data-kind="${kind}">
                                    Open
                                </button>

                                ${status === "completed"
                                    ? `<a class="btn-small" href="/results?test_id=${Number(test.id)}">Results</a>`
                                    : '<span class="text-muted">Results —</span>'
                                }

                                ${canDelete
                                    ? `<button type="button"
                                        class="btn-small btn-small-danger delete-assessment"
                                        data-id="${escapeHtml(test.id)}"
                                        data-kind="${kind}">
                                        Delete
                                    </button>`
                                    : ""
                                }
                            </div>
                        </td>
                    </tr>
                `;
            }).join("")
            : '<tr><td colspan="5">No assessments saved yet.</td></tr>';
    }

    async function loadAssessments() {
        renderAssessments(await api("/api/assessments"));
    }

    async function loadSelectedTest(
        testId,
        kind = "test",
        preservePendingClass = false
    ) {
        const url = kind === "draft"
            ? `/api/test-drafts/${encodeURIComponent(testId)}`
            : `/api/tests/${Number(testId)}`;

        const result = await api(url);

        result.test.kind = kind;

        setSelectedTest(result.test, preservePendingClass);

        await loadAssessments();

        if (selectedTest.status === "in_progress") {
            const current = await api("/api/active-question");

            if (
                !current.test ||
                Number(current.test.id) !== Number(selectedTest.id)
            ) {
                throw new Error("This test is not the active session.");
            }

            await loadActiveTest(current.test);
        }
    }

    async function refreshSelectedTest() {
        if (!selectedTest || selectedTest.kind !== "draft") return;

        await loadSelectedTest(
            selectedTest.id,
            selectedTest.kind,
            true
        );
    }

    async function loadActiveTest(test) {
        activeTestId = Number(test.id);

        byId("activeTestPanel").hidden = false;

        byId("activeTestTitle").textContent = test.test_name;

        byId("activeTestClass").textContent =
            `${test.class_name} — ${test.section} · ${test.academic_year}`;

        const completeTest = await api(
            `/api/tests/${activeTestId}/results`
        );

        const report = completeTest.report;
        const position = Number(test.current_position || 0);

        const question = test.question || report.questions[position - 1];

        byId("questionProgress").textContent =
            `Question ${position} of ${report.questions.length}`;

        byId("currentQuestion").textContent =
            question ? question.question_text : "No active question.";

        byId("currentOptions").innerHTML = question
            ? ["a", "b", "c", "d"].map(letter => `
                <span>
                    <b>${letter.toUpperCase()}</b>
                    ${escapeHtml(question[`option_${letter}`])}
                </span>
            `).join("")
            : "";

        const isFinalQuestion = position >= report.questions.length;
        byId("nextQuestion").disabled = false;
        byId("nextQuestion").textContent =
            isFinalQuestion ? "Finish Test" : "Next Question";
        byId("nextQuestion").className =
            isFinalQuestion ? "btn-success" : "btn-secondary";

        const questionIndex = position - 1;

        const currentAnswers = report.students.map(student => ({
            student,
            answer: student.answers[questionIndex]
        }));

        const answered = currentAnswers.filter(item =>
            item.answer && item.answer.status !== "unanswered"
        ).length;

        const correct = currentAnswers.filter(item =>
            item.answer && item.answer.status === "correct"
        ).length;

        byId("testRosterCount").textContent = report.students.length;
        byId("testResponseCount").textContent = answered;
        byId("testCorrectCount").textContent = correct;
        byId("testUnansweredCount").textContent =
            report.students.length - answered;

        byId("questionResponseTable").innerHTML = currentAnswers.length
            ? currentAnswers.map(item => {
                const response = item.answer || {};

                const result = response.status === "correct"
                    ? '<span class="result-correct">Correct</span>'
                    : response.status === "wrong"
                        ? '<span class="result-wrong">Wrong</span>'
                        : '<span class="text-muted">Not answered</span>';

                return `
                    <tr>
                        <td>${escapeHtml(item.student.student_code)}</td>
                        <td>${escapeHtml(item.student.student_name)}</td>
                        <td>${escapeHtml(response.answer || "—")}</td>
                        <td>${result}</td>
                    </tr>
                `;
            }).join("")
            : '<tr><td colspan="4">No roster in this test.</td></tr>';
    }

    function clearManualQuestionEdit() {
        byId("manualQuestionForm").reset();
        byId("manualQuestionId").value = "";
        byId("saveQuestionButton").textContent = "Add question";
        byId("cancelQuestionEdit").hidden = true;

        showMessage("manualMessage", "");
    }

    function beginQuestionEdit(question) {
        byId("manualQuestionId").value = question.id;
        byId("questionTitle").value = question.question_text;
        byId("optionA").value = question.option_a;
        byId("optionB").value = question.option_b;
        byId("optionC").value = question.option_c;
        byId("optionD").value = question.option_d;
        byId("correctAnswer").value = question.correct_answer;

        byId("saveQuestionButton").textContent = "Save changes";
        byId("cancelQuestionEdit").hidden = false;

        byId("manualQuestionForm").scrollIntoView({
            behavior: "smooth",
            block: "center"
        });
    }

    async function initialize() {
        const [loadedClasses, tests] = await Promise.all([
            api("/api/classes"),
            api("/api/assessments")
        ]);

        classes = loadedClasses;

        byId("testClass").innerHTML =
            '<option value="">Choose an assigned class</option>' +
            classes.map(item => `
                <option value="${Number(item.id)}">
                    ${escapeHtml(item.class_name)} —
                    Section ${escapeHtml(item.section)}
                    (${escapeHtml(item.academic_year)})
                </option>
            `).join("");

        renderAssessments(tests);
        updateWorkflow();
    }

    form.addEventListener("submit", async event => {
        event.preventDefault();

        if (creatingTest || selectedTest) return;

        creatingTest = true;
        byId("createTestButton").disabled = true;

        try {
            const result = await api("/api/test-drafts", {
                method: "POST",
                body: JSON.stringify({
                    test_name: byId("testName").value.trim()
                })
            });

            setSelectedTest({
                ...result.test,
                kind: "draft"
            });

            await loadAssessments();

            showMessage(
                "testMessage",
                `Draft “${result.test.test_name}” created.`
            );
        } catch (error) {
            showMessage("testMessage", error.message, "error");
        } finally {
            creatingTest = false;
            byId("createTestButton").disabled = Boolean(selectedTest);
        }
    });

    byId("newTestButton").addEventListener("click", () => {
        setSelectedTest(null);

        byId("testForm").reset();
        byId("testName").readOnly = false;
        byId("activeTestPanel").hidden = true;

        clearManualQuestionEdit();

        showMessage("testMessage", "");
        showMessage("workflowMessage", "");
    });

    byId("testClass").addEventListener("change", updateWorkflow);

    byId("saveDraftButton").addEventListener("click", async () => {
        if (!selectedTest) return;

        try {
            const result = await api(
                `/api/test-drafts/${encodeURIComponent(selectedTest.id)}`,
                {
                    method: "PATCH",
                    body: JSON.stringify({
                        test_name: byId("testName").value.trim()
                    })
                }
            );

            setSelectedTest(result.test, true);

            await loadAssessments();

            showMessage(
                "testMessage",
                "Draft saved. You can reopen it from Your Assessments."
            );
        } catch (error) {
            showMessage("testMessage", error.message, "error");
        }
    });

    byId("assignTestButton").addEventListener("click", async () => {
        if (!selectedTest) return;

        const classId = byId("testClass").value;

        if (!classId) {
            showMessage(
                "testMessage",
                "Choose a class before assigning the test.",
                "error"
            );
            return;
        }

        if (!selectedTest.questions.length) {
            showMessage(
                "testMessage",
                "Add at least one question before assigning the test.",
                "error"
            );
            return;
        }

        if (!window.confirm("Assign this test to the selected class?")) {
            return;
        }

        const button = byId("assignTestButton");
        button.disabled = true;

        try {
            const result = await api(
                `/api/test-drafts/${encodeURIComponent(selectedTest.id)}/assign`,
                {
                    method: "POST",
                    body: JSON.stringify({
                        class_id: Number(classId)
                    })
                }
            );

            setSelectedTest({
                ...result.test,
                kind: "test"
            });

            await loadAssessments();

            showMessage("testMessage", "Test assigned successfully.");
        } catch (error) {
            showMessage("testMessage", error.message, "error");
        } finally {
            updateWorkflow();
        }
    });

    // MANUAL QUESTION ADD / EDIT

    byId("manualQuestionForm").addEventListener("submit", async event => {
        event.preventDefault();

        if (!selectedTest || savingQuestion) return;

        savingQuestion = true;

        const question = {
            question_text: byId("questionTitle").value.trim(),
            option_a: byId("optionA").value.trim(),
            option_b: byId("optionB").value.trim(),
            option_c: byId("optionC").value.trim(),
            option_d: byId("optionD").value.trim(),
            correct_answer: byId("correctAnswer").value
        };

        const questionId = byId("manualQuestionId").value;
        const button = byId("saveQuestionButton");

        button.disabled = true;

        try {
            await api(
                questionId
                    ? `/api/test-drafts/${encodeURIComponent(selectedTest.id)}/questions/${Number(questionId)}`
                    : `/api/test-drafts/${encodeURIComponent(selectedTest.id)}/questions`,
                {
                    method: questionId ? "PATCH" : "POST",
                    body: JSON.stringify(
                        questionId ? question : { question }
                    )
                }
            );

            clearManualQuestionEdit();

            await refreshSelectedTest();

            showMessage(
                "manualMessage",
                questionId
                    ? "Test question updated."
                    : "Question added to this test."
            );
        } catch (error) {
            showMessage("manualMessage", error.message, "error");
        } finally {
            savingQuestion = false;
            button.disabled = false;
        }
    });

    byId("cancelQuestionEdit").addEventListener(
        "click",
        clearManualQuestionEdit
    );

    byId("testQuestionsTable").addEventListener("click", async event => {
        const button = event.target.closest("button[data-id]");

        if (!button || !selectedTest) return;

        const questionId = Number(button.dataset.id);

        const question = selectedTest.questions.find(
            item => Number(item.id) === questionId
        );

        if (
            button.classList.contains("edit-test-question") &&
            question
        ) {
            beginQuestionEdit(question);
        } else if (
            button.classList.contains("delete-test-question") &&
            window.confirm("Remove this question from the current test?")
        ) {
            try {
                await api(
                    `/api/test-drafts/${encodeURIComponent(selectedTest.id)}/questions/${questionId}`,
                    { method: "DELETE" }
                );

                await refreshSelectedTest();

                showMessage(
                    "testMessage",
                    "Question removed from this test."
                );
            } catch (error) {
                showMessage("testMessage", error.message, "error");
            }
        }
    });

    // ASSESSMENT LIST

    byId("testTable").addEventListener("click", async event => {
        const button = event.target.closest("button[data-id]");

        if (!button) return;

        const testId = button.dataset.id;
        const kind = button.dataset.kind || "test";

        try {
            if (button.classList.contains("open-assessment")) {
                await loadSelectedTest(testId, kind);

                byId("workflowStep5").scrollIntoView({
                    behavior: "smooth",
                    block: "center"
                });

                showMessage(
                    "testMessage",
                    `Opened “${selectedTest.test_name}”.`
                );
            } else if (
                button.classList.contains("delete-assessment")
            ) {
                if (!window.confirm(
                    "Delete this test? This cannot be undone."
                )) return;

                const url = kind === "draft"
                    ? `/api/test-drafts/${encodeURIComponent(testId)}`
                    : `/api/tests/${Number(testId)}`;

                await api(url, { method: "DELETE" });

                if (
                    selectedTest &&
                    String(selectedTest.id) === String(testId)
                ) {
                    setSelectedTest(null);
                    form.reset();
                }

                await loadAssessments();

                showMessage("testMessage", "Test deleted.");
            }
        } catch (error) {
            showMessage("testMessage", error.message, "error");
        }
    });

    // START TEST

    byId("startTestButton").addEventListener("click", async () => {
        if (!selectedTest || selectedTest.class_id === null) return;

        const button = byId("startTestButton");
        button.disabled = true;

        try {
            const result = await api(
                `/api/tests/${Number(selectedTest.id)}/start`,
                { method: "POST" }
            );

            setSelectedTest(result.test, true);

            await loadActiveTest(result.test);
            await loadAssessments();

            showMessage(
                "testMessage",
                "Test started. Use Next question to progress after reviewing responses."
            );

            byId("activeTestPanel").scrollIntoView({
                behavior: "smooth",
                block: "start"
            });
        } catch (error) {
            showMessage("testMessage", error.message, "error");
        } finally {
            updateWorkflow();
        }
    });

    // NEXT QUESTION

    byId("nextQuestion").addEventListener("click", async () => {
        if (!activeTestId) return;

        const completeTest = await api(`/api/tests/${activeTestId}/results`);
        const position = Number(selectedTest.current_position || 0);
        const isFinalQuestion =
            position >= completeTest.report.questions.length;

        if (isFinalQuestion) {
            if (!window.confirm(
                "Finish this test? No further responses will be accepted."
            )) return;

            try {
                const result = await api(
                    `/api/tests/${activeTestId}/finish`,
                    { method: "POST" }
                );

                activeTestId = null;
                setSelectedTest(result.test, true);
                byId("activeTestPanel").hidden = true;
                await loadAssessments();
                showMessage(
                    "testMessage",
                    "Test completed. Results and report exports are now available."
                );
            } catch (error) {
                showMessage("workflowMessage", error.message, "error");
            }
            return;
        }

        if (
            !window.confirm(
                "Move to the next question? The current question's responses are saved."
            )
        ) return;

        try {
            const result = await api(
                `/api/tests/${activeTestId}/next`,
                { method: "POST" }
            );

            await loadActiveTest(result.test);

            showMessage(
                "workflowMessage",
                "Next question is active. The previous question's results remain saved."
            );
        } catch (error) {
            showMessage("workflowMessage", error.message, "error");
        }
    });

    // LIVE SESSION REFRESH

    async function refreshLiveSession() {
        if (
            !activeTestId ||
            !selectedTest ||
            selectedTest.status !== "in_progress"
        ) return;

        try {
            const current = await api("/api/active-question");

            if (
                current.test &&
                Number(current.test.id) === activeTestId
            ) {
                await loadActiveTest(current.test);
            }
        } catch (error) {
            showMessage("workflowMessage", error.message, "error");
        }
    }

    window.addEventListener(
        "qurio-test-questions-changed",
        () => {
            refreshSelectedTest().catch(error =>
                showMessage("testMessage", error.message, "error")
            );
        }
    );

    initialize().catch(error =>
        showMessage("testMessage", error.message, "error")
    );

    window.setInterval(refreshLiveSession, 2500);

})();
