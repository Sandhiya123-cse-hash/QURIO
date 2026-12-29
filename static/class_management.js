"use strict";

(() => {
    const byId = id => document.getElementById(id);

    const classList = byId("classList");
    const roster = byId("studentRoster");
    const isStudentPage = Boolean(roster);

    if (!classList && !roster) return;

    const isAdmin =
        document.body.dataset.role === "admin" ||
        roster?.dataset.role === "admin";

    const escapeHtml = value =>
        String(value ?? "").replace(/[&<>"']/g, char => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;"
        })[char]);

    const normalizeKey = value =>
        String(value || "")
            .toLowerCase()
            .replace(/[—–-]/g, "")
            .replace(/\s+/g, "");

    const normalizeSection = value => {
        let text = String(value || "").trim();
        text = text.replace(/^section\s*/i, "");
        return text.replace(/\s+/g, "").toUpperCase();
    };

    const normalizeCanonicalClassName = value => {
        const match = String(value || "").match(/(\d+)/);
        return match ? `Class ${parseInt(match[1], 10)}` : String(value || "").trim();
    };

    const classNumberError = value => {
        const match = String(value || "").match(/(\d+)/);
        if (!match) return "Enter a valid class number from Class 1 to Class 12.";
        const number = Number(match[1]);
        return number > 12
            ? "Class 13 is not a valid class. The maximum permitted class is Class 12."
            : (number < 1 ? "Enter a valid class number from Class 1 to Class 12." : "");
    };

    let classes = [];
    let regulations = [];
    let selectedClassId = null;
    let students = [];
    let importedStudents = [];
    let editingClassId = null;
    let editingStudentId = null;
    let rolloverPrevious = "";
    let rolloverNew = "";

    // --------------------------------------------------
    // API AND MESSAGE HELPERS
    // --------------------------------------------------

    async function api(url, options = {}) {
        const response = await fetch(url, {
            ...options,
            headers: {
                ...(options.body
                    ? { "Content-Type": "application/json" }
                    : {}),
                ...options.headers
            }
        });

        let data = {};

        try {
            data = await response.json();
        } catch {
            data = {};
        }

        if (!response.ok) {
            throw new Error(
                data.error ||
                data.message ||
                `Request failed (${response.status}).`
            );
        }

        return data;
    }

    function showMessage(id, message, type = "success") {
        const element = byId(id);
        if (!element) return;

        element.textContent = message;
        element.className = message
            ? `message ${type}`
            : "message";
    }

    function toast(message, type = "success") {
        let area = byId("toastArea");

        if (!area) {
            area = document.createElement("div");
            area.id = "toastArea";
            area.style.cssText =
                "position:fixed;right:20px;bottom:20px;z-index:9999;display:grid;gap:8px;";
            document.body.appendChild(area);
        }

        const item = document.createElement("div");
        item.textContent = message;
        item.style.cssText = `
            min-width:240px;
            padding:12px 14px;
            border-radius:9px;
            background:${type === "error" ? "#dc2626" : "#1b6b4c"};
            color:#fff;
            box-shadow:0 8px 24px #0002;
            font-size:13px;
        `;

        area.appendChild(item);
        setTimeout(() => item.remove(), 3500);
    }

    function getShowArchived() {
        return isStudentPage || Boolean(byId("showArchived")?.checked);
    }

    // --------------------------------------------------
    // LOAD AND DISPLAY CLASSES
    // --------------------------------------------------

    async function loadClasses() {
        const query = getShowArchived()
            ? "?include_archived=1"
            : "";

        [classes, regulations] = await Promise.all([
            api(`/api/classes${query}`),
            api("/api/regulations")
        ]);

        if (!Array.isArray(classes)) {
            classes = [];
        }
        regulations = Array.isArray(regulations?.years)
            ? regulations.years
            : [];

        if (isStudentPage) {
            const classId = Number(roster.dataset.classId);

            if (classes.some(item => Number(item.id) === classId)) {
                selectClass(classId);
            } else {
                showMessage(
                    "classMessage",
                    "This class is not available.",
                    "error"
                );

                const table = byId("studentTable");
                if (table) {
                    table.innerHTML =
                        '<tr><td colspan="4">This class is not available.</td></tr>';
                }
            }
        } else if (
            selectedClassId &&
            !classes.some(item =>
                Number(item.id) === Number(selectedClassId)
            )
        ) {
            clearSelectedClass();
        }

        renderClasses();
    }

    async function refreshClasses() {
        await loadClasses();
    }

    function clearSelectedClass() {
        selectedClassId = null;

        if (roster) {
            roster.hidden = true;
        }
    }

    function selectClass(id) {
        const classroom = classes.find(
            item => Number(item.id) === Number(id)
        );

        if (!classroom) return;

        selectedClassId = Number(id);

        if (!roster) return;

        roster.hidden = false;

        if (byId("selectedClassTitle")) {
            byId("selectedClassTitle").textContent =
                `${classroom.class_name} — ${classroom.section}`;
        }

        if (byId("selectedClassMeta")) {
            byId("selectedClassMeta").textContent =
                `${classroom.academic_year}${
                    classroom.is_archived
                        ? " · Archived (read-only)"
                        : ""
                }`;
        }

        updateCardLinks();
        loadStudents();
    }

    // --------------------------------------------------
    // QR CARD LINKS
    // --------------------------------------------------

    function cardPdfUrl(studentId) {
        if (!isAdmin) return "#";

        const parameters = new URLSearchParams();

        if (studentId) {
            parameters.set("student_id", studentId);
        }

        const query = parameters.toString();

        return `/classes/${selectedClassId}/cards.pdf${
            query ? `?${query}` : ""
        }`;
    }

    function updateCardLinks() {
        if (!isAdmin) return;

        const download = byId("cardsDownload");

        if (download) {
            download.href = cardPdfUrl();
        }

        document.querySelectorAll(".student-card-download").forEach(link => {
            link.href = cardPdfUrl(link.dataset.studentId);
        });
    }

    // --------------------------------------------------
    // CLASS DIRECTORY RENDERING
    // --------------------------------------------------

    function renderClasses() {
        if (!classList) return;

        const showArchived = getShowArchived();

        const searchText = (
            byId("classSearch")?.value || ""
        ).trim().toLocaleLowerCase();

        const visibleClasses = classes.filter(item => {
            const matchesArchive =
                showArchived || !item.is_archived;

            const searchableText = [
                item.class_name,
                item.section,
                item.academic_year
            ].join(" ").toLocaleLowerCase();

            return matchesArchive &&
                searchableText.includes(searchText);
        });

        if (isAdmin) {
            renderAdminClasses(visibleClasses);
        } else {
            renderTeacherClasses(visibleClasses, searchText);
        }
    }

    // --------------------------------------------------
    // ADMIN: ACADEMIC YEAR -> CLASS -> SECTION
    // --------------------------------------------------

    function renderAdminClasses(visibleClasses) {
        const years = new Map();

        regulations.forEach(yearName => {
            const yearKey = normalizeKey(yearName);
            if (!years.has(yearKey)) {
                years.set(yearKey, {
                    name: yearName,
                    classes: new Map()
                });
            }
        });

        visibleClasses.forEach(item => {
            const yearKey = normalizeKey(item.academic_year);

            if (!years.has(yearKey)) {
                years.set(yearKey, {
                    name: item.academic_year,
                    classes: new Map()
                });
            }

            const year = years.get(yearKey);
            const classKey = normalizeKey(item.class_name);

            if (!year.classes.has(classKey)) {
                year.classes.set(classKey, {
                    name: item.class_name,
                    sections: []
                });
            }

            year.classes.get(classKey).sections.push(item);
        });

        const sortedYears = Array.from(years.values()).sort(
            (a, b) => a.name.localeCompare(
                b.name,
                undefined,
                { numeric: true, sensitivity: "base" }
            )
        );

        if (!sortedYears.length) {
            classList.innerHTML = `
                <div class="empty-state">
                    <h3>No classrooms found</h3>
                    <p>
                        There are no matching classrooms.
                        Try changing your search or archived filter.
                    </p>
                </div>
            `;
            return;
        }

        const renderSection = item => `
            <article class="section-row ${
                item.is_archived ? "is-archived" : ""
            }">
                <div class="section-main">
                    <strong>
                        <a class="section-name-link" href="/classes/${Number(item.id)}/students">
                            Section ${escapeHtml(
                                normalizeSection(item.section)
                            )}
                        </a>
                    </strong>

                    <span>
                        ${Number(item.student_count || 0)} students
                        · ${escapeHtml(item.academic_year)}
                    </span>

                    ${
                        item.is_archived
                            ? '<span class="promotion-badge">Archived</span>'
                            : ""
                    }
                </div>

                <div class="section-actions">
                    <button
                        class="edit-section edit-class"
                        data-id="${Number(item.id)}"
                        type="button">
                        Edit
                    </button>

                    <button
                        class="${
                            item.is_archived
                                ? "restore-section"
                                : "archive-section"
                        } archive-class"
                        data-id="${Number(item.id)}"
                        data-archived="${Number(item.is_archived)}"
                        type="button">
                        ${item.is_archived ? "Restore" : "Archive"}
                    </button>

                    <button
                        class="delete-section delete-class"
                        data-id="${Number(item.id)}"
                        type="button"
                        ${
                            Number(item.test_count || 0) > 0
                                ? 'disabled title="Delete this class\'s tests first."'
                                : ""
                        }>
                        Delete
                    </button>
                </div>
            </article>
        `;

        classList.innerHTML = sortedYears.map(year => {
            const yearClasses = Array.from(
                year.classes.values()
            ).sort((a, b) =>
                a.name.localeCompare(
                    b.name,
                    undefined,
                    { numeric: true, sensitivity: "base" }
                )
            );

            const sectionCount = yearClasses.reduce(
                (sum, group) => sum + group.sections.length,
                0
            );

            const studentCount = yearClasses.reduce(
                (sum, group) =>
                    sum + group.sections.reduce(
                        (total, item) =>
                            total + Number(item.student_count || 0),
                        0
                    ),
                0
            );

            return `
                <section
                    class="academic-year-card"
                    data-year="${escapeHtml(year.name)}">

                    <button
                        type="button"
                        class="academic-year-head"
                        aria-expanded="false">

                        <span class="year-icon-badge" aria-hidden="true">
                            ▦
                        </span>

                        <span class="academic-year-copy">
                            <h2>${escapeHtml(year.name)}</h2>
                            <span class="academic-year-subtitle">
                                ${yearClasses.length} classes
                                · ${sectionCount} sections
                            </span>
                        </span>

                        <span class="academic-year-student-badge">
                            ${studentCount} students
                        </span>

                        <span class="chevron" aria-hidden="true">›</span>
                    </button>

                    <div class="academic-year-body">
                        ${yearClasses.map(group => {
                            const count = group.sections.reduce(
                                (sum, item) =>
                                    sum + Number(item.student_count || 0),
                                0
                            );

                            group.sections.sort((a, b) =>
                                normalizeSection(a.section).localeCompare(
                                    normalizeSection(b.section),
                                    undefined,
                                    {
                                        numeric: true,
                                        sensitivity: "base"
                                    }
                                )
                            );

                            return `
                                <section class="class-card">

                                    <button
                                        type="button"
                                        class="class-head"
                                        aria-expanded="false">

                                        <span class="class-icon-badge">
                                            ▦
                                        </span>

                                        <span class="class-header-copy">
                                            <h3>${escapeHtml(group.name)}</h3>
                                            <span class="class-header-subtitle">
                                                ${group.sections.length} sections
                                            </span>
                                        </span>

                                        <span class="class-student-badge">
                                            ${count} students
                                        </span>

                                        <span class="chevron">›</span>
                                    </button>

                                    <div class="class-body">
                                        ${group.sections.map(renderSection).join("")}
                                    </div>

                                </section>
                            `;
                        }).join("")}
                    </div>
                </section>
            `;
        }).join("");
    }

    // --------------------------------------------------
    // TEACHER CLASSROOM CARDS
    // --------------------------------------------------

    function renderTeacherClasses(visibleClasses, searchText) {
        classList.innerHTML = visibleClasses.length
            ? visibleClasses.map(item => `
                <a
                    class="teacher-classroom-card"
                    href="/classes/${Number(item.id)}/students"
                    data-classroom-link="${Number(item.id)}">

                    <div class="teacher-class-card-top">
                        <span class="teacher-class-icon">🎓</span>

                        <span class="teacher-class-status ${
                            item.is_archived ? "archived" : ""
                        }">
                            ${item.is_archived ? "Archived" : "Active"}
                        </span>
                    </div>

                    <div class="teacher-class-card-content">
                        <span class="teacher-class-label">CLASSROOM</span>

                        <h3>${escapeHtml(item.class_name)}</h3>

                        <p>
                            Section ${escapeHtml(
                                normalizeSection(item.section)
                            )}
                        </p>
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

                    <h3>
                        ${
                            searchText
                                ? "No classrooms found"
                                : "No classrooms available"
                        }
                    </h3>

                    <p>
                        ${
                            searchText
                                ? "Try another class name, section or academic year."
                                : "Your assigned classrooms will appear here."
                        }
                    </p>
                </div>
            `;
    }

    // --------------------------------------------------
    // STUDENT MANAGEMENT
    // --------------------------------------------------

    
async function loadStudents() {
    if (!selectedClassId) return;

    try {
        const search = encodeURIComponent(
            byId("studentSearch")?.value.trim() || ""
        );

        students = await api(
            `/api/classes/${selectedClassId}/students?search=${search}`
        );

        if (!Array.isArray(students)) {
            students = [];
        }

        const count = byId("studentCount");

        if (count) {
            count.textContent = students.length;
        }

        const studentTable = byId("studentTable");

        if (!studentTable) return;

        studentTable.innerHTML = students.length
            ? students.map((student, index) => {
                const name = String(
                    student.student_name || "Unknown"
                );

                const initial =
                    name.trim().charAt(0).toUpperCase() || "?";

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
                                </span>

                            </div>
                        </td>

                        <td class="q-student-code-cell">
                            <span class="q-student-code">
                                ${escapeHtml(student.student_code)}
                            </span>
                        </td>

                        ${
                            isAdmin
                                ? `
                                    <td class="q-student-actions-cell">
                                        <div class="q-student-actions">

                                            <a
                                                class="q-student-action q-download-action student-card-download"
                                                href="${cardPdfUrl(student.id)}"
                                                data-student-id="${Number(student.id)}">
                                                Download card
                                            </a>

                                            <button
                                                class="q-student-action edit-student"
                                                data-id="${Number(student.id)}"
                                                type="button">
                                                Edit
                                            </button>

                                            <button
                                                class="q-student-action q-remove-action remove-student"
                                                data-id="${Number(student.id)}"
                                                type="button">
                                                Remove
                                            </button>

                                        </div>
                                    </td>
                                `
                                : ""
                        }

                    </tr>
                `;
            }).join("")
            : `
                <tr>
                    <td colspan="${isAdmin ? 3 : 2}">
                        <div class="q-no-students">
                            <span>◎</span>
                            <strong>No students found</strong>
                            <small>
                                Try another search or add students to this class.
                            </small>
                        </div>
                    </td>
                </tr>
            `;

    } catch (error) {
        showMessage("studentMessage", error.message, "error");
    }
}


    // --------------------------------------------------
    // CREATE CLASSROOM
    // --------------------------------------------------

    const classForm = byId("classForm");
    let pendingPromotionPayload = null;

    if (classForm) {
        classForm.addEventListener("submit", async event => {
            event.preventDefault();

            const className =
                byId("className")?.value.trim() || "";

            const section =
                normalizeSection(byId("classSection")?.value || "");

            const academicYear =
                byId("academicYear")?.value.trim() || "";

            const fieldError = byId("classFieldError");

            const invalidClassMessage = classNumberError(className);
            if (invalidClassMessage) {
                if (fieldError) fieldError.textContent = invalidClassMessage;
                toast(invalidClassMessage, "error");
                return;
            }

            if (!className || !section || !academicYear) {
                if (fieldError) {
                    fieldError.textContent =
                        "Complete all classroom fields.";
                }

                toast("Please complete all required fields.", "error");
                return;
            }

            const yearExists = classes.some(item =>
                normalizeKey(item.academic_year) ===
                normalizeKey(academicYear)
            );

            if (!yearExists && classes.length) {
                const previousYears = Array.from(
                    new Set(
                        classes
                            .filter(item => !item.is_archived)
                            .map(item => item.academic_year)
                    )
                );

                if (previousYears.length) {
                    openRollover(previousYears[0], academicYear);
                    return;
                }
            }

            const duplicate = classes.some(item =>
                normalizeKey(item.class_name) === normalizeKey(className) &&
                normalizeSection(item.section) === section &&
                normalizeKey(item.academic_year) ===
                    normalizeKey(academicYear)
            );

            if (duplicate) {
                if (fieldError) {
                    fieldError.textContent =
                        "This class section already exists in the selected academic year.";
                }

                toast("Duplicate section detected.", "error");
                return;
            }

            if (fieldError) fieldError.textContent = "";

            pendingPromotionPayload = {
                class_name: className,
                section,
                academic_year: academicYear
            };

            try {
                const result = await api("/api/classes", {
                    method: "POST",
                    body: JSON.stringify(pendingPromotionPayload)
                });

                if (result.requires_promotion_confirmation) {
                    const eligible = result.eligible || {};
                    byId("promotionModalTitle").textContent =
                        `Creating ${normalizeCanonicalClassName(className)} (${academicYear})`;
                    byId("promotionDialogCopy").textContent =
                        `Would you like to continue with students from ${eligible.source_class || ""} ` +
                        `(${eligible.previous_academic_year || ""}), or create new students?`;
                    byId("promotionSourceHeading").textContent =
                        `ELIGIBLE SOURCE SECTIONS — ${eligible.source_class || ""} ` +
                        `(${eligible.previous_academic_year || ""})`;
                    const sectionRows = (eligible.sections || []).map(section =>
                        `<div class="promotion-section-row">
                            <span>${escapeHtml(section.source_section
                                ? `${eligible.source_class} – Section ${section.source_section}`
                                : eligible.source_class)}
                            → ${escapeHtml(section.destination_section
                                ? `${normalizeCanonicalClassName(className)} – Section ${section.destination_section}`
                                : normalizeCanonicalClassName(className))}</span>
                            <strong>${section.count} ${section.count === 1 ? "Student" : "Students"}</strong>
                        </div>`
                    ).join("");
                    byId("promotionSectionRows").innerHTML =
                        sectionRows || '<p class="text-muted">No eligible students found.</p>';
                    byId("promotionDialog")?.showModal();
                    return;
                }

                classForm.reset();

                showMessage("classMessage", "Classroom created.");
                toast("Classroom created.");

                await refreshClasses();

            } catch (error) {
                showMessage("classMessage", error.message, "error");
            }
        });
    }

    async function finishPromotion(promotion) {
        if (!pendingPromotionPayload) return;
        const continueButton = byId("continuePromotion");
        const createButton = byId("createNewStudents");
        if (continueButton) continueButton.disabled = true;
        if (createButton) createButton.disabled = true;
        try {
            await api("/api/classes", {
                method: "POST",
                body: JSON.stringify({
                    ...pendingPromotionPayload,
                    promotion
                })
            });
            byId("promotionDialog")?.close();
            classForm?.reset();
            pendingPromotionPayload = null;
            showMessage("classMessage",
                promotion === "continue"
                    ? "Classroom created and eligible students continued."
                    : "Classroom created with an empty student list.");
            toast("Classroom created.");
            await refreshClasses();
        } catch (error) {
            showMessage("classMessage", error.message, "error");
        } finally {
            if (continueButton) continueButton.disabled = false;
            if (createButton) createButton.disabled = false;
        }
    }

    byId("continuePromotion")?.addEventListener("click", () => finishPromotion("continue"));
    byId("createNewStudents")?.addEventListener("click", () => finishPromotion("create_new"));

    // --------------------------------------------------
    // TEACHER RECENT CLASSROOM HISTORY
    // --------------------------------------------------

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
                console.warn(
                    "Unable to save recent classroom history.",
                    error
                );
            }
        });
    }

    // --------------------------------------------------
    // EDIT, ARCHIVE, RESTORE AND DELETE CLASSROOM
    // --------------------------------------------------

    if (classList) {
        classList.addEventListener("click", async event => {
            const button = event.target.closest("button[data-id]");
            if (!button) return;

            event.preventDefault();
            event.stopPropagation();

            const id = Number(button.dataset.id);

            const classroom = classes.find(
                item => Number(item.id) === id
            );

            try {
                if (
                    button.classList.contains("edit-class") &&
                    classroom
                ) {
                    editingClassId = id;

                    if (byId("editClassName")) {
                        byId("editClassName").value =
                            classroom.class_name;
                    }

                    if (byId("editClassSection")) {
                        byId("editClassSection").value =
                            classroom.section;
                    }

                    if (byId("editAcademicYear")) {
                        byId("editAcademicYear").value =
                            classroom.academic_year;
                    }

                    byId("classDialog")?.showModal();

                } else if (
                    button.classList.contains("archive-class")
                ) {
                    const archived =
                        button.dataset.archived === "1";

                    if (!window.confirm(
                        `${archived ? "Restore" : "Archive"} this class?`
                    )) return;

                    await api(`/api/classes/${id}/archive`, {
                        method: "POST",
                        body: JSON.stringify({
                            archived: !archived
                        })
                    });

                    if (!archived && byId("showArchived")) {
                        byId("showArchived").checked = true;
                    }

                    await refreshClasses();

                    if (id === selectedClassId) {
                        selectClass(id);
                    }

                } else if (
                    button.classList.contains("delete-tests")
                ) {
                    if (!classroom || !classroom.is_archived) return;

                    const testCount =
                        Number(classroom.test_count || 0);

                    if (!window.confirm(
                        `Delete all ${testCount} tests in this archived class? This permanently removes their student responses, scores, results, and generated reports. Questions used by other tests and student records will be preserved. This cannot be undone.`
                    )) return;

                    const result = await api(
                        `/api/tests?class_id=${id}`,
                        { method: "DELETE" }
                    );

                    showMessage(
                        "classMessage",
                        `Deleted ${Number(result.deleted_count)} tests and their associated results.`
                    );

                    await refreshClasses();

                    if (id === selectedClassId) {
                        if (typeof loadClassTests === "function") {
                            await loadClassTests(id);
                        }
                    }

                } else if (
                    button.classList.contains("delete-class")
                ) {
                    if (!classroom) return;

                    if (!classroom.is_archived) {
                        if (!window.confirm(
                            "Archive this class first? You can restore it later or permanently delete it from the archived list."
                        )) return;

                        await api(`/api/classes/${id}/archive`, {
                            method: "POST",
                            body: JSON.stringify({ archived: true })
                        });

                        if (byId("showArchived")) {
                            byId("showArchived").checked = true;
                        }

                        await refreshClasses();

                        if (id === selectedClassId) {
                            selectClass(id);
                        }

                        return;
                    }

                    if (Number(classroom.test_count || 0) > 0) {
                        showMessage(
                            "classMessage",
                            "Classes with tests and reports cannot be permanently deleted.",
                            "error"
                        );
                        return;
                    }

                    if (!window.confirm(
                        "Permanently delete this archived class? This cannot be undone. The class-specific QR files will be removed; student records will be retained and detached from the class."
                    )) return;

                    await api(`/api/classes/${id}`, {
                        method: "DELETE"
                    });

                    if (id === selectedClassId) {
                        clearSelectedClass();
                    }

                    await refreshClasses();
                }

            } catch (error) {
                showMessage("classMessage", error.message, "error");
            }
        });
    }

    // --------------------------------------------------
    // SAVE CLASS EDIT
    // --------------------------------------------------

    const saveClassEdit = byId("saveClassEdit");

    if (saveClassEdit) {
        saveClassEdit.addEventListener("click", async () => {
            const className =
                byId("editClassName")?.value.trim() || "";

            const section =
                normalizeSection(byId("editClassSection")?.value || "");

            const academicYear =
                byId("editAcademicYear")?.value.trim() || "";

            const invalidClassMessage = classNumberError(className);
            if (invalidClassMessage) {
                showMessage("editClassError", invalidClassMessage, "error");
                return;
            }

            if (!className || !section || !academicYear) {
                showMessage(
                    "editClassError",
                    "Complete all classroom fields.",
                    "error"
                );
                return;
            }

            const duplicate = classes.some(item =>
                Number(item.id) !== Number(editingClassId) &&
                normalizeKey(item.class_name) === normalizeKey(className) &&
                normalizeSection(item.section) === section &&
                normalizeKey(item.academic_year) ===
                    normalizeKey(academicYear)
            );

            if (duplicate) {
                showMessage(
                    "editClassError",
                    "This class section already exists in the selected academic year.",
                    "error"
                );

                toast("Duplicate section detected.", "error");
                return;
            }

            showMessage("editClassError", "");

            try {
                await api(`/api/classes/${editingClassId}`, {
                    method: "PATCH",
                    body: JSON.stringify({
                        class_name: className,
                        section,
                        academic_year: academicYear
                    })
                });

                byId("classDialog")?.close();

                await refreshClasses();

                if (editingClassId === selectedClassId) {
                    selectClass(selectedClassId);
                }

            } catch (error) {
                showMessage("classMessage", error.message, "error");
            }
        });
    }

    // --------------------------------------------------
    // DIALOG CLOSE BUTTONS
    // --------------------------------------------------

    document.querySelectorAll("[data-close-dialog]").forEach(button => {
        button.addEventListener("click", () => {
            button.closest("dialog")?.close();
        });
    });

    // --------------------------------------------------
    // ADD STUDENT
    // --------------------------------------------------

    const studentForm = byId("studentForm");

    if (studentForm) {
        studentForm.addEventListener("submit", async event => {
            event.preventDefault();

            if (!selectedClassId) return;

            try {
                await api(
                    `/api/classes/${selectedClassId}/students`,
                    {
                        method: "POST",
                        body: JSON.stringify({
                            student_code:
                                byId("studentCode")?.value.trim() || "",
                            student_name:
                                byId("studentName")?.value.trim() || ""
                        })
                    }
                );

                studentForm.reset();

                showMessage(
                    "studentMessage",
                    "Student added. Their unique QR identity is ready for card generation."
                );

                await loadStudents();
                await refreshClasses();

            } catch (error) {
                showMessage(
                    "studentMessage",
                    error.message,
                    "error"
                );
            }
        });
    }

    // --------------------------------------------------
    // EDIT AND REMOVE STUDENTS
    // --------------------------------------------------

    const studentTable = byId("studentTable");

    if (studentTable) {
        studentTable.addEventListener("click", async event => {
            const button = event.target.closest("button[data-id]");
            if (!button) return;

            const studentId = Number(button.dataset.id);

            const student = students.find(
                item => Number(item.id) === studentId
            );

            try {
                if (
                    button.classList.contains("edit-student") &&
                    student
                ) {
                    editingStudentId = studentId;

                    if (byId("editStudentCode")) {
                        byId("editStudentCode").value =
                            student.student_code;
                    }

                    if (byId("editStudentName")) {
                        byId("editStudentName").value =
                            student.student_name;
                    }

                    byId("studentDialog")?.showModal();

                } else if (
                    button.classList.contains("remove-student") &&
                    window.confirm(
                        "Remove this student from the class? Their QR identifier and past results will not be reassigned."
                    )
                ) {
                    await api(
                        `/api/classes/${selectedClassId}/students/${studentId}`,
                        { method: "DELETE" }
                    );

                    await loadStudents();
                    await refreshClasses();
                }

            } catch (error) {
                showMessage(
                    "studentMessage",
                    error.message,
                    "error"
                );
            }
        });
    }

    // --------------------------------------------------
    // SAVE STUDENT EDIT
    // --------------------------------------------------

    const saveStudentEdit = byId("saveStudentEdit");

    if (saveStudentEdit) {
        saveStudentEdit.addEventListener("click", async () => {
            try {
                await api(
                    `/api/classes/${selectedClassId}/students/${editingStudentId}`,
                    {
                        method: "PATCH",
                        body: JSON.stringify({
                            student_code:
                                byId("editStudentCode")?.value.trim() || "",
                            student_name:
                                byId("editStudentName")?.value.trim() || ""
                        })
                    }
                );

                byId("studentDialog")?.close();

                await loadStudents();

            } catch (error) {
                showMessage(
                    "studentMessage",
                    error.message,
                    "error"
                );
            }
        });
    }

    // --------------------------------------------------
    // STUDENT SEARCH AND ARCHIVED FILTER
    // --------------------------------------------------

    const studentSearch = byId("studentSearch");

    if (studentSearch) {
        studentSearch.addEventListener("input", loadStudents);
    }

    const showArchived = byId("showArchived");

    if (showArchived) {
        showArchived.addEventListener("change", refreshClasses);
    }

    const classSearch = byId("classSearch");

    if (classSearch) {
        classSearch.addEventListener("input", renderClasses);
    }

    // --------------------------------------------------
    // ACADEMIC YEAR AND CLASS ACCORDIONS
    // --------------------------------------------------

    if (classList) {
        classList.addEventListener("click", event => {
            const yearHead = event.target.closest(
                ".academic-year-head"
            );

            const classHead = event.target.closest(".class-head");

            if (yearHead) {
                const card = yearHead.closest(
                    ".academic-year-card"
                );

                if (!card) return;

                card.classList.toggle("is-open");

                yearHead.setAttribute(
                    "aria-expanded",
                    String(card.classList.contains("is-open"))
                );

                return;
            }

            if (classHead) {
                const card = classHead.closest(".class-card");

                if (!card) return;

                card.classList.toggle("is-open");

                classHead.setAttribute(
                    "aria-expanded",
                    String(card.classList.contains("is-open"))
                );
            }
        });
    }

    // --------------------------------------------------
    // EXPAND ALL / COLLAPSE ALL
    // --------------------------------------------------

    const toggleAll = byId("toggleAll");

    if (toggleAll) {
        toggleAll.addEventListener("click", () => {
            const shouldExpand =
                toggleAll.textContent.trim() === "Expand All";

            document.querySelectorAll(
                ".academic-year-card"
            ).forEach(card => {
                card.classList.toggle("is-open", shouldExpand);
            });

            document.querySelectorAll(
                ".academic-year-head"
            ).forEach(head => {
                head.setAttribute(
                    "aria-expanded",
                    String(shouldExpand)
                );
            });

            document.querySelectorAll(
                ".class-card"
            ).forEach(card => {
                card.classList.toggle("is-open", shouldExpand);
            });

            document.querySelectorAll(
                ".class-head"
            ).forEach(head => {
                head.setAttribute(
                    "aria-expanded",
                    String(shouldExpand)
                );
            });

            toggleAll.textContent = shouldExpand
                ? "Collapse All"
                : "Expand All";
        });
    }

    // --------------------------------------------------
    // ACADEMIC YEAR ROLLOVER
    // --------------------------------------------------

    function promoteClassName(name) {
        // Promote classes 1–11 by one level. Class 12 is the graduating year
        // and is intentionally excluded from carry-forward options.
        const match = String(name).match(/(\d+)/);
        if (!match) return String(name).trim();
        const level = Number(match[1]);
        if (level >= 12) return "Graduating class — not carried forward";
        return `Class ${level + 1}`;
    }

    function openRollover(previousYear, newYear) {
        const dialog = byId("rolloverDialog");

        if (!dialog) {
            toast(
                "The rollover dialog is missing from the page.",
                "error"
            );
            return;
        }

        rolloverPrevious = previousYear;
        rolloverNew = newYear;

        const eligible = classes.filter(item => {
            const match = String(item.class_name || "").match(/(\d+)/);
            const level = match ? Number(match[1]) : null;
            return !item.is_archived &&
                normalizeKey(item.academic_year) === normalizeKey(previousYear) &&
                level !== null && level >= 1 && level < 12;
        });

        if (byId("rolloverSummary")) {
            byId("rolloverSummary").textContent =
                `Previous academic year: ${previousYear} · New academic year: ${newYear}. Classes 1–11 move up one level; Class 12 students graduate and are not carried forward.`;
        }

        if (byId("rolloverClasses")) {
            byId("rolloverClasses").innerHTML =
                eligible.map(item => `
                    <label class="rollover-class-row">
                        <input
                            type="checkbox"
                            class="rollover-class-check"
                            value="${escapeHtml(item.id)}"
                            data-class-name="${escapeHtml(item.class_name)}"
                            checked>

                        <span>
                            <strong data-preview-name="${escapeHtml(item.class_name)}">
                                ${escapeHtml(item.class_name)} - ${escapeHtml(normalizeSection(item.section))}
                            </strong>

                            <small>
                                ${Number(item.student_count || 0)} students
                            </small>

                            <small class="promotion-preview">
                                ${escapeHtml(promoteClassName(item.class_name))} · promoted from ${escapeHtml(item.class_name)} (${escapeHtml(previousYear)})
                            </small>
                        </span>
                    </label>
                `).join("");
        }

        updateRolloverCount();
        dialog.showModal();
    }

    function updateRolloverCount() {
        const selected = document.querySelectorAll(
            ".rollover-class-check:checked"
        ).length;

        const confirmButton = byId("confirmRollover");
        const freshButton = byId("freshRollover");

        if (confirmButton) {
            confirmButton.textContent =
                `Carry over selected (${selected})`;
        }

        if (freshButton) {
            freshButton.textContent =
                `No, start fresh (0 carried over)`;
        }

        document.querySelectorAll(
            ".rollover-class-row"
        ).forEach(row => {
            const checkbox = row.querySelector(
                ".rollover-class-check"
            );

            if (!checkbox) return;

            const name = checkbox.dataset.className || checkbox.value;

            const preview = row.querySelector(
                "[data-preview-name]"
            );

            const badge = row.querySelector(
                ".promotion-preview"
            );

            if (preview) {
                preview.textContent = promoteClassName(name);
            }

            if (badge) {
                badge.textContent = `Carried over from ${rolloverPrevious}`;
            }
        });
    }

    const addRegulation = byId("addRegulation");
    const regulationDialog = byId("regulationDialog");

    if (addRegulation) {
    addRegulation.addEventListener("click", async () => {
        const yearInput = byId("newRegulationYear");
        const errorMessage = byId("regulationFieldError");

        yearInput.value = "";
        errorMessage.textContent = "";

        try {
            const result = await api("/api/regulations");

            // Automatically suggest the next academic year
            yearInput.value = result.next || "";

        } catch (error) {
            errorMessage.textContent =
                "Unable to load the next academic year. Please enter it manually.";
        }

        regulationDialog?.showModal();
    });
}

    byId("cancelRegulation")?.addEventListener("click", () => {
        regulationDialog?.close();
    });

    byId("continueRegulation")?.addEventListener("click", async () => {
        const year = byId("newRegulationYear")?.value.trim() || "";
        try {
            const result = await api("/api/regulations", {
                method: "POST",
                body: JSON.stringify({ academic_year: year })
            });
            regulationDialog?.close();
            toast(`Academic year ${result.academic_year} created.`);
            await refreshClasses();
            const options = await api(
                `/api/regulations/${encodeURIComponent(result.academic_year)}/carry-forward-options`
            );
            if (options.previous_academic_year && options.classes.length) {
                openRollover(options.previous_academic_year, result.academic_year);
            }
        } catch (error) {
            toast(error.message, "error");
            if (byId("regulationFieldError")) {
                byId("regulationFieldError").textContent = error.message;
            }
        }
    });

    const selectAllRollover = byId("selectAllRollover");

    if (selectAllRollover) {
        selectAllRollover.addEventListener("click", () => {
            document.querySelectorAll(
                ".rollover-class-check"
            ).forEach(input => {
                input.checked = true;
            });

            updateRolloverCount();
        });
    }

    const deselectAllRollover = byId("deselectAllRollover");

    if (deselectAllRollover) {
        deselectAllRollover.addEventListener("click", () => {
            document.querySelectorAll(
                ".rollover-class-check"
            ).forEach(input => {
                input.checked = false;
            });

            updateRolloverCount();
        });
    }

    document.addEventListener("change", event => {
        if (
            event.target.classList?.contains(
                "rollover-class-check"
            )
        ) {
            updateRolloverCount();
        }
    });

    const confirmRollover = byId("confirmRollover");

    if (confirmRollover) {
        confirmRollover.addEventListener("click", async () => {
            const selectedIds = Array.from(
                document.querySelectorAll(
                    ".rollover-class-check:checked"
                )
            ).map(input => input.value);

            try {
                await api(
                    `/api/regulations/${encodeURIComponent(rolloverNew)}/carry-forward`,
                    {
                    method: "POST",
                    body: JSON.stringify({
                        class_ids: selectedIds
                    })
                    }
                );

                byId("rolloverDialog")?.close();

                toast("Rollover completed.");

                await refreshClasses();

            } catch (error) {
                toast(error.message, "error");
            }
        });
    }

    const freshRollover = byId("freshRollover");

    if (freshRollover) {
        freshRollover.addEventListener("click", () => {
            byId("rolloverDialog")?.close();
            toast("New regulation kept. Start fresh without copied classes.");
        });
    }

    // --------------------------------------------------
    // STUDENT FILE IMPORT
    // --------------------------------------------------

    function normalizeHeader(value) {
        const header = String(value ?? "")
            .replace(/^\uFEFF/, "")
            .trim()
            .toLowerCase()
            .replace(/[\s-]+/g, "_");

        return ({
            code: "student_code",
            student_id: "student_code",
            student_name: "student_name",
            name: "student_name"
        })[header] || header;
    }

    function displayStudentPreview(rows) {
        importedStudents = rows;

        const previewWrap = byId("studentPreviewWrap");
        const preview = byId("studentPreview");
        const confirmButton = byId("confirmStudentImport");

        if (previewWrap) {
            previewWrap.hidden = false;
        }

        if (preview) {
            preview.innerHTML = rows.length
                ? rows.map(student => `
                    <tr>
                        <td>${escapeHtml(student.student_code)}</td>
                        <td>${escapeHtml(student.student_name)}</td>
                    </tr>
                `).join("")
                : '<tr><td colspan="2">No valid rows to import.</td></tr>';
        }

        if (confirmButton) {
            confirmButton.disabled = rows.length === 0;
        }
    }

    const previewStudents = byId("previewStudents");

    if (previewStudents) {
        previewStudents.addEventListener("click", async () => {
            const fileInput = byId("studentFile");
            const file = fileInput?.files?.[0];

            displayStudentPreview([]);
            showMessage("studentImportMessage", "");

            if (!file) {
                showMessage(
                    "studentImportMessage",
                    "Choose a CSV or XLSX file first.",
                    "error"
                );
                return;
            }

            if (
                file.size === 0 ||
                file.size > 5 * 1024 * 1024
            ) {
                showMessage(
                    "studentImportMessage",
                    "File must be between 1 byte and 5 MB.",
                    "error"
                );
                return;
            }

            if (!selectedClassId) {
                showMessage(
                    "studentImportMessage",
                    "Select a classroom first.",
                    "error"
                );
                return;
            }

            try {
                if (typeof XLSX === "undefined") {
                    throw new Error(
                        "The spreadsheet reader did not load. Check the connection and try again."
                    );
                }

                const workbook = XLSX.read(
                    await file.arrayBuffer(),
                    { type: "array" }
                );

                if (!workbook.SheetNames.length) {
                    throw new Error("No worksheet found.");
                }

                const records = XLSX.utils.sheet_to_json(
                    workbook.Sheets[workbook.SheetNames[0]],
                    {
                        defval: "",
                        raw: false
                    }
                );

                if (!records.length) {
                    throw new Error(
                        "The file contains no student rows."
                    );
                }

                const rows = records.map(record => {
                    const normalized = {};

                    Object.entries(record).forEach(([key, value]) => {
                        normalized[normalizeHeader(key)] =
                            String(value ?? "").trim();
                    });

                    return {
                        student_code:
                            normalized.student_code || "",
                        student_name:
                            normalized.student_name || ""
                    };
                }).filter(row =>
                    row.student_code || row.student_name
                );

                const errors = [];

                const existingStudents = await api(
                    `/api/classes/${selectedClassId}/students`
                );

                const seen = new Set(
                    existingStudents.map(student =>
                        String(student.student_code).toLowerCase()
                    )
                );

                rows.forEach((row, index) => {
                    if (!row.student_code) {
                        errors.push(
                            `Row ${index + 2}: student code is missing.`
                        );
                    }

                    if (!row.student_name) {
                        errors.push(
                            `Row ${index + 2}: student name is missing.`
                        );
                    }

                    const key = row.student_code.toLowerCase();

                    if (row.student_code && seen.has(key)) {
                        errors.push(
                            `Row ${index + 2}: duplicate student code ${row.student_code}.`
                        );
                    }

                    if (row.student_code) {
                        seen.add(key);
                    }
                });

                if (!rows.length) {
                    errors.push("No student rows found.");
                }

                if (errors.length) {
                    throw new Error(
                        errors.slice(0, 8).join(" ")
                    );
                }

                displayStudentPreview(rows);

                showMessage(
                    "studentImportMessage",
                    `${rows.length} rows validated. Review the preview before importing.`
                );

            } catch (error) {
                showMessage(
                    "studentImportMessage",
                    error.message,
                    "error"
                );
            }
        });
    }

    // --------------------------------------------------
    // CONFIRM STUDENT IMPORT
    // --------------------------------------------------

    const confirmStudentImport = byId("confirmStudentImport");

    if (confirmStudentImport) {
        confirmStudentImport.addEventListener("click", async () => {
            if (!importedStudents.length || !selectedClassId) {
                return;
            }

            if (!window.confirm(
                `Import ${importedStudents.length} students into this class?`
            )) return;

            confirmStudentImport.disabled = true;

            try {
                const result = await api(
                    `/api/classes/${selectedClassId}/students/import`,
                    {
                        method: "POST",
                        body: JSON.stringify({
                            students: importedStudents
                        })
                    }
                );

                showMessage(
                    "studentImportMessage",
                    result.message || "Students imported successfully."
                );

                if (byId("studentFile")) {
                    byId("studentFile").value = "";
                }

                if (byId("studentPreviewWrap")) {
                    byId("studentPreviewWrap").hidden = true;
                }

                importedStudents = [];

                await loadStudents();
                await refreshClasses();

            } catch (error) {
                showMessage(
                    "studentImportMessage",
                    error.message,
                    "error"
                );

                confirmStudentImport.disabled = false;
            }
        });
    }

    // --------------------------------------------------
    // DOWNLOAD STUDENT CSV TEMPLATE
    // --------------------------------------------------

    const studentTemplate = byId("studentTemplate");

    if (studentTemplate) {
        studentTemplate.addEventListener("click", () => {
            const csv =
                "Student Code,Student Name\r\nSTU001,Arun Kumar\r\nSTU002,Priya";

            const url = URL.createObjectURL(
                new Blob([csv], { type: "text/csv" })
            );

            const link = document.createElement("a");

            link.href = url;
            link.download = "qurio_student_template.csv";

            document.body.appendChild(link);
            link.click();
            link.remove();

            URL.revokeObjectURL(url);
        });
    }

    // --------------------------------------------------
    // INITIAL LOAD
    // --------------------------------------------------

    refreshClasses().catch(error => {
        showMessage(
            "classMessage",
            error.message,
            "error"
        );

        console.error(
            "Unable to load classrooms:",
            error
        );
    });

})();