"use strict";

(() => {
    const classList = document.getElementById("classList");
    const roster = document.getElementById("studentRoster");
    const isStudentPage = Boolean(roster);
    if (!classList && !roster) return;

    const byId = id => document.getElementById(id);
    const isAdmin =
    document.body.dataset.role === "admin" ||
    roster?.dataset.role === "admin";
    
    const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
    const normalizeKey = value => String(value || "").toLowerCase().replace(/\s+/g, "");
    const normalizeSection = value => {
        let text = String(value || "").trim();
        if (/^section\s/i.test(text)) text = text.replace(/^section\s*/i, "");
        return text.replace(/\s+/g, "").toUpperCase();
    };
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

    function toast(text, type = "success") {
        let area = document.getElementById("toastArea");
        if (!area) {
            area = document.createElement("div");
            area.id = "toastArea";
            area.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:9999;display:grid;gap:8px";
            document.body.appendChild(area);
        }
        const item = document.createElement("div");
        item.textContent = text;
        item.style.cssText = `min-width:240px;padding:12px 14px;border-radius:9px;background:${type === "error" ? "#dc2626" : "#1b6b4c"};color:#fff;box-shadow:0 8px 24px #0002;font-size:13px`;
        area.appendChild(item);
        setTimeout(() => item.remove(), 3500);
    }

    async function loadClasses() {
        const showArchived = isStudentPage || Boolean(byId("showArchived")?.checked);
        classes = await api(`/api/classes${showArchived ? "?include_archived=1" : ""}`);

        if (isStudentPage) {
            const classId = Number(roster.dataset.classId);
            if (classes.some(item => Number(item.id) === classId)) {
                selectClass(classId);
            } else {
                showMessage("classMessage", "This class is not available.", "error");
                byId("studentTable").innerHTML =
                    '<tr><td colspan="3">This class is not available.</td></tr>';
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
        
        loadStudents();
        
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

    



function renderClasses() {
    if (!classList) return;
<<<<<<< HEAD

    const showArchived = byId("showArchived").checked;

    const visibleClasses = classes.filter(item =>
        showArchived || !item.is_archived
    );

    const groups = new Map();

    visibleClasses.forEach(item => {
        const key = item.class_name.trim().toLocaleLowerCase();

        if (!groups.has(key)) {
            groups.set(key, {
                name: item.class_name,
                sections: []
            });
        }

        groups.get(key).sections.push(item);
    });

    const sortedGroups = Array.from(groups.values()).sort(
        (a, b) => a.name.localeCompare(
            b.name,
            undefined,
            { numeric: true, sensitivity: "base" }
        )
    );

    if (!sortedGroups.length) {
        classList.innerHTML = `
            <div class="q-empty-directory">
                <span class="q-empty-symbol">⌂</span>
                <h3>No classrooms found</h3>
                <p>
                    ${showArchived
                        ? "There are no classrooms to display."
                        : "Create a classroom or check the archived classrooms."}
                </p>
            </div>
        `;
        return;
    }

    classList.innerHTML = sortedGroups.map(group => {
        const sections = group.sections.sort((a, b) =>
            a.section.localeCompare(
                b.section,
                undefined,
                { numeric: true, sensitivity: "base" }
            )
        );

        const totalStudents = sections.reduce(
            (total, item) => total + Number(item.student_count || 0),
            0
        );

        return `
            <section class="q-class-group">

                <div class="q-class-group-heading">
                    <div class="q-class-group-title">
                        <span class="q-class-symbol">▦</span>
                        <div>
                            <h3>${escapeHtml(group.name)}</h3>
                            <p>${sections.length} ${
                                sections.length === 1 ? "section" : "sections"
                            }</p>
                        </div>
                    </div>

                    <div class="q-group-total">
                        <strong>${totalStudents}</strong>
                        <span>Students</span>
                    </div>
                </div>

                <div class="q-section-directory">

                    ${sections.map(item => `
                        <article class="q-section-entry ${
                            item.is_archived ? "q-section-archived" : ""
                        }">

                            <a
                                class="q-section-open"
                                href="/classes/${Number(item.id)}/students"
                                aria-label="Open ${escapeHtml(group.name)} section ${escapeHtml(item.section)}"
                            >
                                <span class="q-section-code">
                                    ${escapeHtml(item.section.trim().toUpperCase())}
                                </span>

                                <span class="q-section-details">
                                    <strong>
                                        Section ${escapeHtml(item.section.trim().toUpperCase())}
                                    </strong>
                                    <small>
                                        ${escapeHtml(item.academic_year)}
                                        ${item.is_archived ? " · Archived" : ""}
                                    </small>
                                </span>

                                <span class="q-section-stats">
                                    <strong>${Number(item.student_count)}</strong>
                                    <small>Students</small>
                                </span>

                                ${!isAdmin ? `
                                    <span class="q-section-stats q-test-stats">
                                        <strong>${Number(item.test_count)}</strong>
                                        <small>Tests</small>
                                    </span>
                                ` : ""}

                                <span class="q-section-arrow">↗</span>
                            </a>

                            ${isAdmin ? `
                                <div class="q-section-controls">

                                    <button
                                        type="button"
                                        class="q-control-button edit-class"
                                        data-id="${Number(item.id)}"
                                        title="Edit classroom"
                                    >Edit</button>

                                    <button
                                        type="button"
                                        class="q-control-button archive-class"
                                        data-id="${Number(item.id)}"
                                        data-archived="${Number(item.is_archived)}"
                                        title="${item.is_archived ? "Restore" : "Archive"} classroom"
                                    >${item.is_archived ? "Restore" : "Archive"}</button>

                                    <button
                                        type="button"
                                        class="q-control-button q-delete-button delete-class"
                                        data-id="${Number(item.id)}"
                                        title="Delete classroom"
                                        ${item.is_archived && Number(item.test_count) > 0
                                            ? "disabled title=\"Delete this class's tests first.\""
                                            : ""}
                                    >Delete</button>

                                </div>
                            ` : ""}

                        </article>
                    `).join("")}

                </div>

            </section>
        `;
    }).join("");
}

=======

    const showArchived = byId("showArchived").checked;
    const searchText = (byId("classSearch")?.value || "")
        .trim()
        .toLocaleLowerCase();

    const visibleClasses = classes.filter(item => {
        const matchesArchive = showArchived || !item.is_archived;

        const searchableText = [
            item.class_name,
            item.section,
            item.academic_year
        ].join(" ").toLocaleLowerCase();

        return matchesArchive && searchableText.includes(searchText);
    });

    // Academic year -> class -> section hierarchy for administrators.
    if (isAdmin) {
        const years = new Map();
        visibleClasses.forEach(item => {
            const yearKey = normalizeKey(item.academic_year);
            if (!years.has(yearKey)) years.set(yearKey, { name: item.academic_year, classes: new Map() });
            const year = years.get(yearKey);
            const classKey = normalizeKey(item.class_name);
            if (!year.classes.has(classKey)) year.classes.set(classKey, { name: item.class_name, sections: [] });
            year.classes.get(classKey).sections.push(item);
        });
        const renderSection = item => `
            <article class="section-row${item.is_archived ? " is-archived" : ""}">
                <div class="section-main">
                    <strong><a href="/classes/${Number(item.id)}/students">Section ${escapeHtml(normalizeSection(item.section))}</a></strong>
                    <span>${Number(item.student_count)} students · ${escapeHtml(item.academic_year)}</span>
                    ${item.is_archived ? '<span class="promotion-badge">Archived</span>' : ""}
                </div>
                <div class="section-actions">
                    <button class="edit-section edit-class" data-id="${Number(item.id)}" type="button">Edit</button>
                    <button class="${item.is_archived ? "restore-section" : "archive-section"} archive-class" data-id="${Number(item.id)}" data-archived="${Number(item.is_archived)}" type="button">${item.is_archived ? "Restore" : "Archive"}</button>
                    <button class="delete-section delete-class" data-id="${Number(item.id)}" type="button" ${Number(item.test_count) > 0 ? "disabled" : ""}>Delete</button>
                </div>
            </article>`;
        classList.innerHTML = years.size ? Array.from(years.values()).map(year => {
            const yearClasses = Array.from(year.classes.values());
            const sectionCount = yearClasses.reduce((sum, group) => sum + group.sections.length, 0);
            const studentCount = yearClasses.reduce((sum, group) => sum + group.sections.reduce((n, item) => n + Number(item.student_count || 0), 0), 0);
            return `<section class="academic-year-card" data-year="${escapeHtml(year.name)}">
                <button type="button" class="academic-year-head" aria-expanded="false">
                    <span class="year-icon-badge" aria-hidden="true">▦</span>
                    <span class="academic-year-copy"><h2>${escapeHtml(year.name)}</h2><span class="academic-year-subtitle">${yearClasses.length} classes · ${sectionCount} sections</span></span>
                    <span class="academic-year-student-badge">${studentCount} students</span>
                    <span class="chevron" aria-hidden="true">›</span>
                </button>
                <div class="academic-year-body">${yearClasses.map(group => {
                    const count = group.sections.reduce((sum, item) => sum + Number(item.student_count || 0), 0);
                    return `<section class="class-card"><button type="button" class="class-head" aria-expanded="false">
                        <span class="class-icon-badge" aria-hidden="true">▦</span>
                        <span class="class-header-copy"><h3>${escapeHtml(group.name)}</h3><span class="class-header-subtitle">${group.sections.length} sections</span></span>
                        <span class="class-student-badge">${count} students</span>
                        <span class="chevron" aria-hidden="true">›</span>
                    </button><div class="class-body">${group.sections.map(renderSection).join("")}</div></section>`;
                }).join("")}</div></section>`;
        }).join("") : '<p class="empty-state">No matching classes found.</p>';
        return;
    }

    // Creative classroom cards for teachers.
    classList.innerHTML = visibleClasses.length
        ? visibleClasses.map(item => `
            <a class="teacher-classroom-card"
               href="/classes/${Number(item.id)}/students"
               data-classroom-link="${Number(item.id)}">

                <div class="teacher-class-card-top">
                    <span class="teacher-class-icon">🎓</span>
                    <span class="teacher-class-status ${item.is_archived ? "archived" : ""}">
                        ${item.is_archived ? "Archived" : "Active"}
                    </span>
                </div>

                <div class="teacher-class-card-content">
                    <span class="teacher-class-label">CLASSROOM</span>
                    <h3>${escapeHtml(item.class_name)}</h3>
                    <p>Section ${escapeHtml(item.section.trim().toUpperCase())}</p>
                </div>

                <div class="teacher-class-card-details">
                    <div>
                        <small>ACADEMIC YEAR</small>
                        <strong>${escapeHtml(item.academic_year)}</strong>
                    </div>

                    <div>
                        <small>ASSESSMENTS</small>
                        <strong>${Number(item.test_count || 0)}</strong>
                    </div>
                </div>

                <div class="teacher-class-card-footer">
                    <span>Open Classroom</span>
                    <span>↗</span>
                </div>

            </a>
        `).join("")
        : `
            <div class="teacher-class-empty">
                <span>🏫</span>
                <h3>${searchText ? "No classrooms found" : "No classrooms available"}</h3>
                <p>
                    ${searchText
                        ? "Try another class name, section or academic year."
                        : "Your assigned classrooms will appear here."}
                </p>
            </div>
        `;
}

>>>>>>> 5daadfd (teacher account is modified)
    async function refreshClasses() {
        await loadClasses();
    }


async function loadStudents() {
    if (!selectedClassId) return;

    const search = encodeURIComponent(
        byId("studentSearch").value.trim()
    );

    try {
        students = await api(
            `/api/classes/${selectedClassId}/students?search=${search}`
        );

        byId("studentCount").textContent = students.length;

        const studentTable = byId("studentTable");

        studentTable.innerHTML = students.length
            ? students.map((student, index) => {
                const name = String(student.student_name || "Unknown");
                const initial = name.trim().charAt(0).toUpperCase() || "?";

                const colors = [
                    "q-avatar-sage",
                    "q-avatar-blue",
                    "q-avatar-peach",
                    "q-avatar-lilac",
                    "q-avatar-teal"
                ];

                const avatarColor = colors[index % colors.length];

                return `
                    <tr class="q-student-entry">

                        <td class="q-student-identity-cell">
                            <div class="q-student-identity">

                                <span class="q-student-avatar ${avatarColor}">
                                    ${escapeHtml(initial)}
                                </span>

                                <span class="q-student-info">
                                    <strong>${escapeHtml(name)}</strong>
                                    <small>Student record</small>
                                </span>

                            </div>
                        </td>

                        <td class="q-student-code-cell">
                            <span class="q-student-code">
                                ${escapeHtml(student.student_code)}
                            </span>
                        </td>

                        <td class="q-student-qr-cell">
                            <span class="q-qr-indicator">▦</span>
                            <span>
                                <strong>QR-${String(student.id).padStart(3, "0")}</strong>
                                <small>Unique identity</small>
                            </span>
                        </td>

                        ${isAdmin ? `
                            <td class="q-student-actions-cell">

                                <div class="q-student-actions">

                                    <a
                                        class="q-student-action q-download-action student-card-download"
                                        href="${cardPdfUrl(student.id)}"
                                        data-student-id="${Number(student.id)}"
                                        title="Download student QR card"
                                    >
                                        Download card
                                    </a>

                                    <button
                                        class="q-student-action edit-student"
                                        data-id="${Number(student.id)}"
                                        type="button"
                                    >Edit</button>

                                    <button
                                        class="q-student-action q-remove-action remove-student"
                                        data-id="${Number(student.id)}"
                                        type="button"
                                    >Remove</button>

                                </div>

                            </td>
                        ` : ""}

                    </tr>
                `;
            }).join("")
            : `
                <tr>
                    <td colspan="${isAdmin ? 4 : 3}">
                        <div class="q-no-students">
                            <span>◎</span>
                            <strong>No students found</strong>
                            <small>Try another search or add students to this class.</small>
                        </div>
                    </td>
                </tr>
            `;

    } catch (error) {
        showMessage("studentMessage", error.message, "error");
    }
}



    const classForm = byId("classForm");
    if (classForm) classForm.addEventListener("submit", async event => {
        event.preventDefault();
        const className = byId("className").value.trim();
        const section = normalizeSection(byId("classSection").value);
        const academicYear = byId("academicYear").value.trim();
        const yearExists = classes.some(item => normalizeKey(item.academic_year) === normalizeKey(academicYear));
        if (!yearExists && classes.length) {
            const previousYears = Array.from(new Set(classes.filter(item => !item.is_archived).map(item => item.academic_year)));
            if (previousYears.length) {
                openRollover(previousYears[0], academicYear);
                return;
            }
        }
        const duplicate = classes.some(item =>
            normalizeKey(item.class_name) === normalizeKey(className) &&
            normalizeSection(item.section) === section &&
            normalizeKey(item.academic_year) === normalizeKey(academicYear));
        if (!className || !section || !academicYear) {
            byId("classFieldError").textContent = "Complete all classroom fields.";
            toast("Please complete all required fields.", "error");
            return;
        }
        if (duplicate) {
            byId("classFieldError").textContent = "This class section already exists in the selected academic year.";
            toast("Duplicate section detected.", "error");
            return;
        }
        byId("classFieldError").textContent = "";
        try {
            await api("/api/classes", {
                method: "POST",
                body: JSON.stringify({
                    class_name: className,
                    section: section,
                    academic_year: academicYear
                })
            });
            byId("classForm").reset();
            showMessage("classMessage", "Classroom created.");
            toast("Classroom created.");
            await refreshClasses();
        } catch (error) {
            showMessage("classMessage", error.message, "error");
        }
    });
    if (classList && !isAdmin) {
        classList.addEventListener("click", event => {
            const link = event.target.closest("[data-classroom-link]");
            if (!link) return;

            const classId = Number(link.dataset.classroomLink);

            try {
                const recent = JSON.parse(
                    localStorage.getItem("qurio_recent_classrooms") || "[]"
                );

                const updated = [
                    classId,
                    ...recent.filter(id => Number(id) !== classId)
                ].slice(0, 5);

                localStorage.setItem(
                    "qurio_recent_classrooms",
                    JSON.stringify(updated)
                );
             } catch (error) {
                console.warn("Unable to save recent classroom history.", error);
             }
        });
}

    if (classList) classList.addEventListener("click", async event => {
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

    

    const saveClassEdit = byId("saveClassEdit");
    if (saveClassEdit) saveClassEdit.addEventListener("click", async () => {
        const className = byId("editClassName").value.trim();
        const section = normalizeSection(byId("editClassSection").value);
        const academicYear = byId("editAcademicYear").value.trim();
        const duplicate = classes.some(item =>
            Number(item.id) !== editingClassId &&
            normalizeKey(item.class_name) === normalizeKey(className) &&
            normalizeSection(item.section) === section &&
            normalizeKey(item.academic_year) === normalizeKey(academicYear));
        if (duplicate) {
            byId("editClassError").textContent = "This class section already exists in the selected academic year.";
            toast("Duplicate section detected.", "error");
            return;
        }
        byId("editClassError").textContent = "";
        try {
            await api(`/api/classes/${editingClassId}`, {
                method: "PATCH",
                body: JSON.stringify({
                    class_name: className,
                    section: section,
                    academic_year: academicYear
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
    if (classList) classList.addEventListener("click", event => {
        const yearHead = event.target.closest(".academic-year-head");
        const classHead = event.target.closest(".class-head");
        if (yearHead) {
            const card = yearHead.closest(".academic-year-card");
            card.classList.toggle("is-open");
            yearHead.setAttribute("aria-expanded", String(card.classList.contains("is-open")));
        }
        if (classHead) {
            const card = classHead.closest(".class-card");
            card.classList.toggle("is-open");
            classHead.setAttribute("aria-expanded", String(card.classList.contains("is-open")));
        }
    });

    const toggleAll = byId("toggleAll");
    if (toggleAll) toggleAll.addEventListener("click", () => {
        const shouldExpand = toggleAll.textContent.trim() === "Expand All";
        document.querySelectorAll(".academic-year-card").forEach(card => card.classList.toggle("is-open", shouldExpand));
        document.querySelectorAll(".academic-year-head").forEach(head => head.setAttribute("aria-expanded", String(shouldExpand)));
        document.querySelectorAll(".class-card").forEach(card => card.classList.toggle("is-open", shouldExpand));
        document.querySelectorAll(".class-head").forEach(head => head.setAttribute("aria-expanded", String(shouldExpand)));
        toggleAll.textContent = shouldExpand ? "Collapse All" : "Expand All";
    });

    function promoteClassName(name) {
        const match = String(name).match(/(\d+)(?!.*\d)/);
        if (!match) return String(name);
        const number = Number(match[1]) + 1;
        return String(name).replace(match[1], String(number).padStart(match[1].length, "0"));
    }

    let rolloverPrevious = "";
    let rolloverNew = "";
    function openRollover(previousYear, newYear) {
        rolloverPrevious = previousYear;
        rolloverNew = newYear;
        const eligible = new Map();
        classes.filter(item => !item.is_archived && normalizeKey(item.academic_year) === normalizeKey(previousYear)).forEach(item => {
            const key = normalizeKey(item.class_name);
            if (!eligible.has(key)) eligible.set(key, { name: item.class_name, sections: [], students: 0 });
            const group = eligible.get(key);
            group.sections.push(normalizeSection(item.section));
            group.students += Number(item.student_count || 0);
        });
        byId("rolloverSummary").textContent = `Previous academic year: ${previousYear} · New academic year: ${newYear}`;
        byId("rolloverClasses").innerHTML = Array.from(eligible.values()).map((group, index) => `
            <label class="rollover-class-row">
                <input type="checkbox" class="rollover-class-check" value="${escapeHtml(group.name)}" checked>
                <span><strong data-preview-name="${escapeHtml(group.name)}">${escapeHtml(group.name)}</strong>
                <small>${group.sections.join(", ")} · ${group.students} students</small>
                <small class="promotion-preview">Promoted from ${escapeHtml(group.name)} (${escapeHtml(previousYear)})</small></span>
            </label>`).join("");
        updateRolloverCount();
        byId("rolloverDialog").showModal();
    }
    function updateRolloverCount() {
        const selected = document.querySelectorAll(".rollover-class-check:checked").length;
        byId("confirmRollover").textContent = `Carry over selected (${selected})`;
        byId("freshRollover").textContent = `No, start fresh (${selected ? 0 : 0} carried over)`;
        const auto = byId("autoIncrement").checked;
        document.querySelectorAll(".rollover-class-row").forEach(row => {
            const checkbox = row.querySelector(".rollover-class-check");
            const name = checkbox.value;
            const preview = row.querySelector("[data-preview-name]");
            const badge = row.querySelector(".promotion-preview");
            preview.textContent = auto ? promoteClassName(name) : name;
            badge.textContent = auto
                ? `Promoted from ${name} (${rolloverPrevious})`
                : `Carried over from ${rolloverPrevious}`;
        });
    }
    if (byId("addRegulation")) byId("addRegulation").addEventListener("click", () => {
        byId("academicYear").focus();
        toast("Enter the new academic year in the classroom form.");
    });
    if (byId("autoIncrement")) byId("autoIncrement").addEventListener("change", updateRolloverCount);
    if (byId("selectAllRollover")) byId("selectAllRollover").addEventListener("click", () => {
        document.querySelectorAll(".rollover-class-check").forEach(input => input.checked = true);
        updateRolloverCount();
    });
    if (byId("deselectAllRollover")) byId("deselectAllRollover").addEventListener("click", () => {
        document.querySelectorAll(".rollover-class-check").forEach(input => input.checked = false);
        updateRolloverCount();
    });
    document.addEventListener("change", event => {
        if (event.target.classList?.contains("rollover-class-check")) updateRolloverCount();
    });
    if (byId("confirmRollover")) byId("confirmRollover").addEventListener("click", async () => {
        const selected = Array.from(document.querySelectorAll(".rollover-class-check:checked")).map(input => input.value);
        try {
            await api("/api/classes/rollover", { method: "POST", body: JSON.stringify({
                previous_year: rolloverPrevious,
                new_year: rolloverNew,
                class_names: selected,
                auto_increment: byId("autoIncrement").checked
            }) });
            byId("rolloverDialog").close();
            toast("Rollover completed.");
            await refreshClasses();
        } catch (error) {
            toast(error.message, "error");
        }
    });
    if (byId("freshRollover")) byId("freshRollover").addEventListener("click", () => byId("rolloverDialog").close());
    const classSearch = byId("classSearch");

    if (classSearch) {
        classSearch.addEventListener("input", renderClasses);
    }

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