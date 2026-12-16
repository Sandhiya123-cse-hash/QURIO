"use strict";

(() => {
    const classList = document.getElementById("classList");
    const roster = document.getElementById("studentRoster");
    const isStudentPage = Boolean(roster);
    if (!classList && !roster) return;

    const byId = id => document.getElementById(id);
    const isAdmin = document.body.dataset.role === "admin";
    const classTests = byId("classTests");
    const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
    let classes = [];
    let selectedClassId = null;
    let students = [];
    let importedStudents = [];
    let editingClassId = null;
    let editingStudentId = null;

    async function api(url, options = {}) {
        const response = await fetch(url, {
            ...options,
            headers: {
                ...(options.body ? { "Content-Type": "application/json" } : {}),
                ...options.headers
            }
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Request failed.");
        return data;
    }

    function showMessage(id, text, type = "success") {
        const element = byId(id);
        if (!element) return;
        element.textContent = text;
        element.className = text ? `message ${type}` : "message";
    }

    async function loadClasses() {
        const showArchived = isStudentPage || byId("showArchived").checked || isAdmin;
        classes = await api(`/api/classes${showArchived ? "?include_archived=1" : ""}`);

        if (isStudentPage) {
            const classId = Number(roster.dataset.classId);
            if (classes.some(item => Number(item.id) === classId)) {
                selectClass(classId);
            } else {
                showMessage("classMessage", "This class is not available.", "error");
                byId("studentTable").innerHTML =
                    '<tr><td colspan="4">This class is not available.</td></tr>';
            }
        } else if (selectedClassId &&
            !classes.some(item => Number(item.id) === selectedClassId)) {
            clearSelectedClass();
        }
        renderClasses();
    }

    function clearSelectedClass() {
        selectedClassId = null;
        if (roster) roster.hidden = true;
    }

    function selectClass(id) {
        const classroom = classes.find(item => Number(item.id) === id);
        if (!classroom) return;
        selectedClassId = id;
        if (!roster) return;
        roster.hidden = false;
        byId("selectedClassTitle").textContent = `${classroom.class_name} — ${classroom.section}`;
        byId("selectedClassMeta").textContent =
            `${classroom.academic_year}${classroom.is_archived ? " · Archived (read-only)" : ""}`;
        updateCardLinks();
        const classTestLink = byId("classTestLink");
        if (classTestLink) classTestLink.href = `/tests?class_id=${id}`;
        loadStudents();
        if (!isAdmin) loadClassTests(id);
        renderClasses();
    }

    function cardPdfUrl(studentId) {
        if (!isAdmin) return "#";
        const parameters = new URLSearchParams();
        if (studentId) parameters.set("student_id", studentId);
        const query = parameters.toString();
        return `/classes/${selectedClassId}/cards.pdf${query ? `?${query}` : ""}`;
    }

    function updateCardLinks() {
        if (!isAdmin) return;
        byId("cardsDownload").href = cardPdfUrl();
        document.querySelectorAll(".student-card-download").forEach(link => {
            link.href = cardPdfUrl(link.dataset.studentId);
        });
    }

    async function loadClassTests(classId) {
        const target = byId("classTests");
        try {
            const tests = await api(`/api/tests?class_id=${classId}`);
            if (!tests.length) {
                target.innerHTML = '<p class="empty-state">No tests assigned to this class yet.</p>';
                return;
            }
            const details = await Promise.all(tests.map(item =>
                api(`/api/tests/${Number(item.id)}`)
            ));
            const classroom = classes.find(item => Number(item.id) === Number(classId));
            target.innerHTML = details.map(({ test }) => {
                const action = test.status === "completed"
                    ? `<a class="text-link" href="/results?test_id=${Number(test.id)}">View report →</a>`
                    : `<a class="text-link" href="/tests?class_id=${Number(test.class_id)}">${test.status === "in_progress" ? "Open session →" : "Manage test →"}</a>`;
                const deleteAction = classroom && classroom.is_archived
                    ? `<button class="btn-small btn-small-danger delete-test" data-test-id="${Number(test.id)}" data-test-name="${escapeHtml(test.test_name)}" type="button">Delete Test</button>`
                    : "";
                const questions = test.questions.map(question =>
                    `<li>Q${Number(question.position)} · ${escapeHtml(question.question_text)}</li>`
                ).join("");
                return `<article class="class-test-item">
                    <div class="class-test-heading">
                        <div><strong>${escapeHtml(test.test_name)}</strong><span class="status-badge status-${escapeHtml(test.status)}">${escapeHtml(test.status.replace("_", " "))}</span></div>
                        <div>${action}${deleteAction}</div>
                    </div>
                    <ol>${questions}</ol>
                </article>`;
            }).join("");
        } catch (error) {
            target.innerHTML = `<p class="message error">${escapeHtml(error.message)}</p>`;
        }
    }

    

function renderClasses() {
    if (!classList) return;
    const showArchived = byId("showArchived").checked;
    const visibleClasses = classes.filter(item =>
        showArchived || !item.is_archived
    );

    const groups = new Map();
    visibleClasses.forEach(item => {
        const key = item.class_name.trim().toLocaleLowerCase();
        if (!groups.has(key)) {
            groups.set(key, { name: item.class_name, sections: [] });
        }
        groups.get(key).sections.push(item);
    });

    const standardSections = ["A", "B", "C", "D"];
    const renderSection = (className, sectionName, sectionClasses, archivedExists) => {
        if (!sectionClasses.length) {
            if (archivedExists) {
                return `<div class="section-card section-card-empty">
                    <strong>Section ${escapeHtml(sectionName)}</strong>
                    <small>Archived · show archived</small>
                </div>`;
            }
            return isAdmin ? `
                <button class="section-card add-section" type="button"
                    data-class-name="${escapeHtml(className)}"
                    data-section="${escapeHtml(sectionName)}">
                    <strong>+ Add Section ${escapeHtml(sectionName)}</strong>
                </button>
            ` : `<div class="section-card section-card-empty" aria-hidden="true"></div>`;
        }

        return sectionClasses.map(item => `
            <article class="section-card${item.is_archived ? " is-archived" : ""}">
                <a class="section-card-link"
                    href="/classes/${Number(item.id)}/students"
                    aria-label="${escapeHtml(item.class_name)} Section ${escapeHtml(item.section)}, ${Number(item.student_count)} students, ${escapeHtml(item.academic_year)}. Open student management">
                    <strong>Section ${escapeHtml(sectionName)}</strong>
                    <span>${Number(item.student_count)} students</span>
                    <small>${escapeHtml(item.academic_year)}</small>
                    ${item.is_archived ? '<small class="section-archived">Archived</small>' : ""}
                    ${!isAdmin ? `<small>${Number(item.test_count)} tests</small>` : ""}
                </a>
                ${isAdmin ? `
                    <div class="section-card-actions">
                        <button class="icon-button edit-class"
                            data-id="${Number(item.id)}" type="button">Edit</button>
                        <button class="icon-button archive-class"
                            data-id="${Number(item.id)}"
                            data-archived="${Number(item.is_archived)}"
                            type="button">${item.is_archived ? "Restore" : "Archive"}</button>
                        <button class="icon-button delete-class"
                            data-id="${Number(item.id)}" type="button"
                            ${item.is_archived && Number(item.test_count) > 0
                                ? "disabled title=\"Delete this class's tests first.\""
                                : ""}>Delete</button>
                    </div>
                ` : ""}
            </article>
        `).join("");
    };

    classList.innerHTML = groups.size ? Array.from(groups.values()).map(group => {
        const allGroupSections = classes.filter(item =>
            item.class_name.trim().toLocaleLowerCase() === group.name.trim().toLocaleLowerCase()
        );
        const assignedSections = new Set(
            group.sections.map(item => item.section.trim().toLocaleUpperCase())
        );
        allGroupSections.forEach(item =>
            assignedSections.add(item.section.trim().toLocaleUpperCase())
        );
        const sectionNames = [
            ...standardSections,
            ...Array.from(assignedSections)
                .filter(section => !standardSections.includes(section))
                .sort((left, right) => left.localeCompare(right, undefined, {
                    numeric: true,
                    sensitivity: "base"
                }))
        ];
        const cards = sectionNames.flatMap(section => {
            const matching = group.sections.filter(item =>
                item.section.trim().toLocaleUpperCase() === section
            );
            const archivedExists = allGroupSections.some(item =>
                item.is_archived &&
                item.section.trim().toLocaleUpperCase() === section
            );
            return [renderSection(group.name, section, matching, archivedExists)];
        }).join("");

        return `
            <section class="class-row" aria-label="${escapeHtml(group.name)} sections">
                <div class="class-row-heading">
                    <h3>${escapeHtml(group.name)}</h3>
                    <span>${group.sections.length} ${group.sections.length === 1 ? "section" : "sections"}</span>
                </div>
                <div class="class-sections">${cards}</div>
            </section>
        `;
    }).join("") : `
        <p class="empty-state">
            ${showArchived ? "No classes found." : "No active classes yet."}
        </p>
    `;
}


    async function refreshClasses() {
        await loadClasses();
    }

    async function loadStudents() {
        if (!selectedClassId) return;
        const search = encodeURIComponent(byId("studentSearch").value.trim());
        try {
            students = await api(`/api/classes/${selectedClassId}/students?search=${search}`);
            byId("studentCount").textContent = students.length;
            byId("studentTable").innerHTML = students.length ? students.map(student => `
                <tr>
                    <td><span class="code-chip">${escapeHtml(student.student_code)}</span></td>
                    <td>${escapeHtml(student.student_name)}</td>
                    <td class="token-cell">S${String(student.id).padStart(3, "0")}</td>
                    <td class="table-actions">
                        ${isAdmin ? `<a class="btn-small student-card-download" data-student-id="${Number(student.id)}" href="${cardPdfUrl(Number(student.id))}">Card PDF</a>
                        <button type="button" class="btn-small edit-student" data-id="${Number(student.id)}">Edit</button>
                        <button type="button" class="btn-small btn-small-danger remove-student" data-id="${Number(student.id)}">Remove</button>` : '<span class="text-muted">View only</span>'}
                    </td>
                </tr>`).join("") :
                '<tr><td colspan="4">No students match this search.</td></tr>';
        } catch (error) {
            showMessage("studentMessage", error.message, "error");
        }
    }

    const classForm = byId("classForm");
    if (classForm) classForm.addEventListener("submit", async event => {
        event.preventDefault();
        try {
            await api("/api/classes", {
                method: "POST",
                body: JSON.stringify({
                    class_name: byId("className").value.trim(),
                    section: byId("classSection").value.trim(),
                    academic_year: byId("academicYear").value.trim()
                })
            });
            byId("classForm").reset();
            showMessage("classMessage", "Class created.");
            await refreshClasses();
        } catch (error) {
            showMessage("classMessage", error.message, "error");
        }
    });

    if (classList) classList.addEventListener("click", async event => {
        const addSection = event.target.closest("button.add-section");
        if (addSection) {
            byId("className").value = addSection.dataset.className;
            byId("classSection").value = addSection.dataset.section;
            byId("academicYear").focus();
            return;
        }

        const button = event.target.closest("button[data-id]");
        if (!button) return;

        event.preventDefault();
        event.stopPropagation();
        const id = Number(button.dataset.id);
        const classroom = classes.find(item => Number(item.id) === id);
        try {
            if (button.classList.contains("edit-class") && classroom) {
                editingClassId = id;
                byId("editClassName").value = classroom.class_name;
                byId("editClassSection").value = classroom.section;
                byId("editAcademicYear").value = classroom.academic_year;
                byId("classDialog").showModal();
            } else if (button.classList.contains("archive-class")) {
                const archived = button.dataset.archived === "1";
                if (!window.confirm(`${archived ? "Restore" : "Archive"} this class?`)) return;
                await api(`/api/classes/${id}/archive`, {
                    method: "POST",
                    body: JSON.stringify({ archived: !archived })
                });
                if (!archived) byId("showArchived").checked = true;
                await refreshClasses();
                if (id === selectedClassId) selectClass(id);
            } else if (button.classList.contains("delete-tests")) {
                if (!classroom || !classroom.is_archived) return;
                const testCount = Number(classroom.test_count);
                if (!window.confirm(
                    `Delete all ${testCount} tests in this archived class? This permanently removes their student responses, scores, results, and generated reports. Questions used by other tests and student records will be preserved. This cannot be undone.`
                )) return;
                const result = await api(`/api/tests?class_id=${id}`, {
                    method: "DELETE"
                });
                showMessage(
                    "classMessage",
                    `Deleted ${Number(result.deleted_count)} tests and their associated results.`
                );
                await refreshClasses();
                if (id === selectedClassId) await loadClassTests(id);
            } else if (button.classList.contains("delete-class")) {
                if (!classroom) return;
                if (!classroom.is_archived) {
                    if (!window.confirm("Archive this class first? You can restore it later or permanently delete it from the archived list.")) return;
                    await api(`/api/classes/${id}/archive`, {
                        method: "POST",
                        body: JSON.stringify({ archived: true })
                    });
                    byId("showArchived").checked = true;
                    await refreshClasses();
                    if (id === selectedClassId) selectClass(id);
                    return;
                }
                if (Number(classroom.test_count) > 0) {
                    showMessage("classMessage", "Classes with tests and reports cannot be permanently deleted.", "error");
                    return;
                }
                if (!window.confirm("Permanently delete this archived class? This cannot be undone. The class-specific QR files will be removed; student records will be retained and detached from the class.")) return;
                await api(`/api/classes/${id}`, { method: "DELETE" });
                if (id === selectedClassId) clearSelectedClass();
                await refreshClasses();
            }
        } catch (error) {
            showMessage("classMessage", error.message, "error");
        }
    });

    if (classTests) classTests.addEventListener("click", async event => {
        const button = event.target.closest(".delete-test[data-test-id]");
        if (!button) return;
        const testId = Number(button.dataset.testId);
        const testName = button.dataset.testName;
        if (!window.confirm(
            `Delete "${testName}"? This permanently removes the test, all student responses, scores, results, and generated reports. Questions used by other tests and student records will be preserved. This cannot be undone.`
        )) return;
        try {
            await api(`/api/tests/${testId}`, { method: "DELETE" });
            showMessage(
                "classMessage",
                `Deleted "${testName}" and its associated results.`
            );
            await refreshClasses();
            if (selectedClassId !== null) {
                await loadClassTests(selectedClassId);
            }
        } catch (error) {
            showMessage("classMessage", error.message, "error");
        }
    });

    const saveClassEdit = byId("saveClassEdit");
    if (saveClassEdit) saveClassEdit.addEventListener("click", async () => {
        try {
            await api(`/api/classes/${editingClassId}`, {
                method: "PATCH",
                body: JSON.stringify({
                    class_name: byId("editClassName").value.trim(),
                    section: byId("editClassSection").value.trim(),
                    academic_year: byId("editAcademicYear").value.trim()
                })
            });
            byId("classDialog").close();
            await refreshClasses();
            if (editingClassId === selectedClassId) selectClass(selectedClassId);
        } catch (error) {
            showMessage("classMessage", error.message, "error");
        }
    });

    document.querySelectorAll("[data-close-dialog]").forEach(button => {
        button.addEventListener("click", () => button.closest("dialog").close());
    });

    const studentForm = byId("studentForm");
    if (studentForm) studentForm.addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedClassId) return;
        try {
            await api(`/api/classes/${selectedClassId}/students`, {
                method: "POST",
                body: JSON.stringify({
                    student_code: byId("studentCode").value.trim(),
                    student_name: byId("studentName").value.trim()
                })
            });
            byId("studentForm").reset();
            showMessage("studentMessage", "Student added. Their unique QR identity is ready for card generation.");
            await loadStudents();
            await refreshClasses();
        } catch (error) {
            showMessage("studentMessage", error.message, "error");
        }
    });

    const studentTable = byId("studentTable");
    if (studentTable) studentTable.addEventListener("click", async event => {
        const button = event.target.closest("button[data-id]");
        if (!button) return;
        const studentId = Number(button.dataset.id);
        const student = students.find(item => Number(item.id) === studentId);
        try {
            if (button.classList.contains("edit-student") && student) {
                editingStudentId = studentId;
                byId("editStudentCode").value = student.student_code;
                byId("editStudentName").value = student.student_name;
                byId("studentDialog").showModal();
            } else if (button.classList.contains("remove-student") &&
                       window.confirm("Remove this student from the class? Their QR identifier and past results will not be reassigned.")) {
                await api(`/api/classes/${selectedClassId}/students/${studentId}`, { method: "DELETE" });
                await loadStudents();
                await refreshClasses();
            }
        } catch (error) {
            showMessage("studentMessage", error.message, "error");
        }
    });

    const saveStudentEdit = byId("saveStudentEdit");
    if (saveStudentEdit) saveStudentEdit.addEventListener("click", async () => {
        try {
            await api(`/api/classes/${selectedClassId}/students/${editingStudentId}`, {
                method: "PATCH",
                body: JSON.stringify({
                    student_code: byId("editStudentCode").value.trim(),
                    student_name: byId("editStudentName").value.trim()
                })
            });
            byId("studentDialog").close();
            await loadStudents();
        } catch (error) {
            showMessage("studentMessage", error.message, "error");
        }
    });

    const studentSearch = byId("studentSearch");
    if (studentSearch) studentSearch.addEventListener("input", () => loadStudents());
    const showArchived = byId("showArchived");
    if (showArchived) showArchived.addEventListener("change", refreshClasses);

    function normalizeHeader(value) {
        const header = String(value ?? "").replace(/^\uFEFF/, "").trim().toLowerCase().replace(/[\s-]+/g, "_");
        return ({
            code: "student_code",
            student_id: "student_code",
            student_name: "student_name",
            name: "student_name"
        })[header] || header;
    }

    function displayStudentPreview(rows) {
        importedStudents = rows;
        byId("studentPreviewWrap").hidden = false;
        byId("studentPreview").innerHTML = rows.length ? rows.map(student => `
            <tr><td>${escapeHtml(student.student_code)}</td><td>${escapeHtml(student.student_name)}</td></tr>
        `).join("") : '<tr><td colspan="2">No valid rows to import.</td></tr>';
        byId("confirmStudentImport").disabled = rows.length === 0;
    }

    const previewStudents = byId("previewStudents");
    if (previewStudents) previewStudents.addEventListener("click", async () => {
        const file = byId("studentFile").files[0];
        displayStudentPreview([]);
        showMessage("studentImportMessage", "");
        if (!file) {
            showMessage("studentImportMessage", "Choose a CSV or XLSX file first.", "error");
            return;
        }
        if (file.size === 0 || file.size > 5 * 1024 * 1024) {
            showMessage("studentImportMessage", "File must be between 1 byte and 5 MB.", "error");
            return;
        }
        try {
            if (typeof XLSX === "undefined") throw new Error("The spreadsheet reader did not load. Check the connection and try again.");
            const workbook = XLSX.read(await file.arrayBuffer(), { type: "array" });
            if (!workbook.SheetNames.length) throw new Error("No worksheet found.");
            const records = XLSX.utils.sheet_to_json(workbook.Sheets[workbook.SheetNames[0]], { defval: "", raw: false });
            if (!records.length) throw new Error("The file contains no student rows.");
            const rows = records.map(record => {
                const normalized = {};
                Object.entries(record).forEach(([key, value]) => normalized[normalizeHeader(key)] = String(value ?? "").trim());
                return {
                    student_code: normalized.student_code || "",
                    student_name: normalized.student_name || ""
                };
            }).filter(row => row.student_code || row.student_name);
            const errors = [];
            const existingStudents = await api(`/api/classes/${selectedClassId}/students`);
            const seen = new Set(existingStudents.map(student => student.student_code.toLocaleLowerCase()));
            rows.forEach((row, index) => {
                if (!row.student_code) errors.push(`Row ${index + 2}: student code is missing.`);
                if (!row.student_name) errors.push(`Row ${index + 2}: student name is missing.`);
                const key = row.student_code.toLocaleLowerCase();
                if (row.student_code && seen.has(key)) errors.push(`Row ${index + 2}: duplicate student code ${row.student_code}.`);
                if (row.student_code) seen.add(key);
            });
            if (!rows.length) errors.push("No student rows found.");
            if (errors.length) throw new Error(errors.slice(0, 8).join(" "));
            displayStudentPreview(rows);
            showMessage("studentImportMessage", `${rows.length} rows validated. Review the preview before importing.`);
        } catch (error) {
            showMessage("studentImportMessage", error.message, "error");
        }
    });

    const confirmStudentImport = byId("confirmStudentImport");
    if (confirmStudentImport) confirmStudentImport.addEventListener("click", async () => {
        if (!importedStudents.length || !selectedClassId) return;
        if (!window.confirm(`Import ${importedStudents.length} students into this class?`)) return;
        byId("confirmStudentImport").disabled = true;
        try {
            const result = await api(`/api/classes/${selectedClassId}/students/import`, {
                method: "POST",
                body: JSON.stringify({ students: importedStudents })
            });
            showMessage("studentImportMessage", result.message);
            byId("studentFile").value = "";
            byId("studentPreviewWrap").hidden = true;
            importedStudents = [];
            await loadStudents();
            await refreshClasses();
        } catch (error) {
            showMessage("studentImportMessage", error.message, "error");
            byId("confirmStudentImport").disabled = false;
        }
    });

    const studentTemplate = byId("studentTemplate");
    if (studentTemplate) studentTemplate.addEventListener("click", () => {
        const csv = "Student Code,Student Name\r\nSTU001,Arun Kumar\r\nSTU002,Priya";
        const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
        const link = document.createElement("a");
        link.href = url;
        link.download = "plickers_student_template.csv";
        link.click();
        URL.revokeObjectURL(url);
    });

    refreshClasses().catch(error => showMessage("classMessage", error.message, "error"));
})();