"use strict";

(() => {
    const video = document.getElementById("video");
    if (!video) return;

    const canvas = document.getElementById("canvas");
    const qrOverlay = document.getElementById("qrOverlay");
    const startButton = document.getElementById("startCamera");
    const stopButton = document.getElementById("stopCamera");
    const nextQuestionButton = document.getElementById("nextQuestionButton");
    const zoomControl = document.getElementById("cameraZoom");
    const zoomLabel = document.getElementById("zoomLevel");
    const statusText = document.getElementById("scannerStatus");
    const scanLog = document.getElementById("scanLog");

    const seenStudentIds = new Set();
    const scanInterval = 400;

    let cameraStream = null;
    let scanning = false;
    let scanBusy = false;
    let scanTimer = null;
    let sessionTimer = null;
    let activeResponseKey = null;
    let context = null;


    function drawQrBoxes(cards, frameWidth, frameHeight) {
        if (!qrOverlay) return;
        const rect = qrOverlay.getBoundingClientRect();
        const dpr = window.devicePixelRatio || 1;
        qrOverlay.width = Math.max(1, Math.round(rect.width * dpr));
        qrOverlay.height = Math.max(1, Math.round(rect.height * dpr));
        const ctx = qrOverlay.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, rect.width, rect.height);
        if (!frameWidth || !frameHeight) return;

        // Match the video element's object-fit: contain letterboxing exactly.
        const scale = Math.min(rect.width / frameWidth, rect.height / frameHeight);
        const offsetX = (rect.width - frameWidth * scale) / 2;
        const offsetY = (rect.height - frameHeight * scale) / 2;
        const palette = {
            recorded: { color: "#16a34a", label: "SCANNED" },
            duplicate: { color: "#2563eb", label: "ALREADY SCANNED" },
            invalid_answer: { color: "#d97706", label: "HOLD STEADY · CHECKING ORIENTATION" },
            wrong_class: { color: "#dc2626", label: "WRONG CLASS" },
            unknown_student: { color: "#dc2626", label: "NOT REGISTERED" },
            invalid_qr: { color: "#dc2626", label: "INVALID QR" },
            error: { color: "#dc2626", label: "SCAN ERROR" }
        };

        for (const card of cards || []) {
            if (!Array.isArray(card.points) || card.points.length !== 4) continue;
            let style = palette[card.status] || { color: "#64748b", label: "QR DETECTED" };
            if (!card.marker_found) style = { color: "#d97706", label: "QR FOUND · MARKER?" };
            const points = card.points.map(([x, y]) => ({
                x: x * scale + offsetX,
                y: y * scale + offsetY
            }));
            ctx.beginPath();
            ctx.moveTo(points[0].x, points[0].y);
            points.slice(1).forEach(point => ctx.lineTo(point.x, point.y));
            ctx.closePath();
            ctx.lineWidth = 3;
            ctx.strokeStyle = style.color;
            ctx.shadowColor = "rgba(0,0,0,.65)";
            ctx.shadowBlur = 5;
            ctx.stroke();
            ctx.shadowBlur = 0;
            ctx.fillStyle = `${style.color}24`;
            ctx.fill();

            const label = card.answer ? `${style.label} · ${card.answer}` : style.label;
            ctx.font = "700 12px system-ui, sans-serif";
            const labelWidth = Math.min(rect.width - 8, ctx.measureText(label).width + 18);
            const labelX = Math.max(4, Math.min(points[0].x, rect.width - labelWidth - 4));
            const labelY = Math.max(24, points[0].y - 7);
            ctx.fillStyle = style.color;
            ctx.fillRect(labelX, labelY - 21, labelWidth, 22);
            ctx.fillStyle = "#ffffff";
            ctx.font = "700 12px system-ui, sans-serif";
            ctx.fillText(label, labelX + 9, labelY - 6, labelWidth - 14);
        }
    }

    function clearQrBoxes() {
        if (!qrOverlay) return;
        const ctx = qrOverlay.getContext("2d");
        ctx.clearRect(0, 0, qrOverlay.width, qrOverlay.height);
    }

    async function api(url, options = {}) {
        const response = await fetch(url, options);

        let data;

        try {
            data = await response.json();
        } catch {
            throw new Error("The server returned an invalid response.");
        }

        if (!response.ok) {
            throw new Error(
                data.error || data.message || "Server request failed."
            );
        }

        return data;
    }

    function setCameraStatus(message, active = false) {
        if (statusText) statusText.textContent = message;

        const cameraLabel = document.getElementById("cameraStatusLabel");
        const cameraIndicator = document.getElementById("cameraIndicator");
        const scanIndicator = document.getElementById("scanIndicator");
        const cameraCard = document.querySelector(".camera-card");

        if (cameraLabel) {
            cameraLabel.textContent = cameraStream
                ? (scanning ? "Scanning" : "Camera paused")
                : "Camera stopped";
        }

        if (cameraIndicator) {
            cameraIndicator.classList.toggle("camera-live", active);
        }

        if (scanIndicator) {
            scanIndicator.textContent = scanning
                ? "Scanning"
                : cameraStream ? "Paused" : "Standby";

            scanIndicator.classList.toggle("is-scanning", scanning);
        }

        if (cameraCard) {
            cameraCard.classList.toggle("scanning-active", scanning);
        }
    }

    function addLog(message, type = "") {
        if (!scanLog) return;

        const placeholder = scanLog.querySelector(".activity-empty");
        if (placeholder) placeholder.remove();

        const item = document.createElement("li");
        item.className = type;
        item.textContent =
            `${new Date().toLocaleTimeString()} · ${message}`;

        scanLog.prepend(item);

        while (scanLog.children.length > 12) {
            scanLog.lastElementChild.remove();
        }

        const pulse = document.getElementById("activityPulse");

        if (pulse) {
            pulse.classList.add("pulse-on");

            window.setTimeout(() => {
                pulse.classList.remove("pulse-on");
            }, 450);
        }
    }

    async function updateProgress() {
        if (!context || !context.question) return;

        try {
            let summary;

            if (context.test) {
                const result = await api(
                    `/api/tests/${context.test.id}/results`
                );

                const report = result.report;

                const currentAnswers = report.students.map(
                    student =>
                        student.answers[
                            context.test.current_position - 1
                        ]
                );

                const answered = currentAnswers.filter(
                    answer => answer && answer.status !== "unanswered"
                ).length;

                const correct = currentAnswers.filter(
                    answer => answer && answer.status === "correct"
                ).length;

                summary = {
                    total_students: report.students.length,
                    submitted: answered,
                    correct,
                    unanswered: report.students.length - answered
                };

            } else {
                const result = await api(
                    `/api/results?question_id=${encodeURIComponent(context.question.id)}`
                );

                summary = result.summary;
            }

            const total = Number(summary.total_students) || 0;
            const submitted = Number(summary.submitted) || 0;

            const percentage = total
                ? Math.round(submitted / total * 100)
                : 0;

            const responsesCount = document.getElementById("responsesCount");
            const correctCount = document.getElementById("correctCount");
            const unansweredCount = document.getElementById("unansweredCount");
            const progressText = document.getElementById("progressText");
            const progressBar = document.getElementById("progressBar");
            const detectedCount = document.getElementById("detectedCount");

            if (responsesCount) responsesCount.textContent = submitted;
            if (correctCount) correctCount.textContent = Number(summary.correct) || 0;

            if (unansweredCount) {
                unansweredCount.textContent =
                    summary.unanswered === undefined
                        ? Math.max(0, total - submitted)
                        : summary.unanswered;
            }

            if (progressText) {
                progressText.textContent =
                    `${submitted}/${total} students · ${percentage}%`;
            }

            if (progressBar) {
                progressBar.style.width = `${percentage}%`;
            }

            if (detectedCount) {
                detectedCount.textContent =
                    Math.max(seenStudentIds.size, submitted);
            }

            if (total > 0 && submitted >= total && scanning) {
                stopCamera();

                setCameraStatus(
                    `Scanning completed! All ${total} students have submitted their answers.`,
                    false
                );

                addLog(
                    `Class scanning completed: ${submitted}/${total} responses received.`,
                    "scan-success"
                );
            }

        } catch (error) {
            setCameraStatus(
                `Unable to refresh response progress: ${error.message}`,
                false
            );
        }
    }

    async function updateSession() {
        try {
            const result = await api("/api/active-question");

            const responseKey = result.test
                ? `test-${result.test.id}-question-${result.question ? result.question.id : "none"}`
                : `question-${result.question ? result.question.id : "none"}`;

            if (
                activeResponseKey !== null &&
                activeResponseKey !== responseKey
            ) {
                seenStudentIds.clear();
            }

            activeResponseKey = responseKey;

            context = {
                question: result.question,
                test: result.test
            };
            if (nextQuestionButton) {
                const isFinalQuestion =
                    result.test &&
                    Number(result.test.current_position || 0) >=
                    Number(result.test.question_count || 0);
                nextQuestionButton.disabled = !result.test;
                nextQuestionButton.textContent =
                    isFinalQuestion ? "Finish Test" : "Next Question →";
            }

            const classLabel = document.getElementById("activeClass");
            const testLabel = document.getElementById("activeTest");
            const questionLabel = document.getElementById("activeQuestion");
            const optionsContainer = document.getElementById("activeQuestionOptions");

            if (result.test) {
                if (classLabel) {
                    classLabel.textContent =
                        `${result.test.class_name} — ${result.test.section}`;
                }

                if (testLabel) {
                    testLabel.textContent = result.test.test_name;
                }

                if (questionLabel) {
                    questionLabel.textContent = result.question
                        ? `Q${result.test.current_position} of ${result.test.question_count || 0}: ${result.question.question_text}`
                        : "No active question";
                }

                if (optionsContainer) {
                    optionsContainer.innerHTML = "";
                    if (result.question) {
                        ["a", "b", "c", "d"].forEach(letter => {
                            const option = result.question[`option_${letter}`];
                            if (!option) return;
                            const item = document.createElement("span");
                            item.textContent = `${letter.toUpperCase()}. ${option}`;
                            optionsContainer.appendChild(item);
                        });
                    }
                }

            } else if (result.question) {
                if (classLabel) classLabel.textContent = "Legacy question session";
                if (testLabel) testLabel.textContent = "Standalone question";

                if (questionLabel) {
                    questionLabel.textContent =
                        `Q${result.question.id}: ${result.question.question_text}`;
                }
                if (optionsContainer) {
                    optionsContainer.innerHTML = "";
                    ["a", "b", "c", "d"].forEach(letter => {
                        const option = result.question[`option_${letter}`];
                        if (!option) return;
                        const item = document.createElement("span");
                        item.textContent = `${letter.toUpperCase()}. ${option}`;
                        optionsContainer.appendChild(item);
                    });
                }

            } else {
                if (classLabel) classLabel.textContent = "No active test";
                if (testLabel) testLabel.textContent = "Start a test from the Tests page";
                if (questionLabel) questionLabel.textContent = "No question active";
                if (optionsContainer) optionsContainer.innerHTML = "";
            }

            await updateProgress();

        } catch (error) {
            setCameraStatus(
                `Unable to load session: ${error.message}`,
                false
            );
        }
    }

    function processScanResult(result) {
        const student = result.student_name || "Unknown student";
        const answer = result.answer || "—";

        if (result.student_id !== undefined) {
            seenStudentIds.add(Number(result.student_id));
        }

        if (result.status === "recorded") {
            addLog(
                `${student}: answer ${answer} recorded (${result.is_correct ? "correct" : "wrong"})`,
                "scan-success"
            );

        } else if (result.status === "duplicate") {
            addLog(`${student} already responded to this question.`, "scan-duplicate");

        } else if (result.status === "wrong_class") {
            addLog(`${student} is not on this test's class roster.`, "scan-error");

        } else if (result.status === "unknown_student") {
            addLog("Unknown student QR detected.", "scan-error");

        } else if (
            result.status === "invalid_qr" ||
            result.status === "invalid_answer"
        ) {
            addLog("QR or answer orientation could not be validated.", "scan-error");

        } else if (result.status === "error") {
            addLog(
                result.message || "The response could not be processed.",
                "scan-error"
            );
        }
    }
    async function scanFrame() {
        if (!scanning || scanBusy) return;

        scanBusy = true;

        try {
            if (
                video.readyState >= video.HAVE_CURRENT_DATA &&
                video.videoWidth > 0
            ) {
                canvas.width = video.videoWidth;
                canvas.height = video.videoHeight;

                const canvasContext = canvas.getContext("2d", {
                    willReadFrequently: true
                });

                canvasContext.drawImage(
                    video, 0, 0, canvas.width, canvas.height
                );

                const blob = await new Promise(resolve => {
                    canvas.toBlob(resolve, "image/jpeg", 0.92);
                });

                if (!blob) {
                    throw new Error("Could not capture a camera frame.");
                }

                const formData = new FormData();
                formData.append("frame", blob, "classroom.jpg");

                const result = await api("/api/scan-frame", {
                    method: "POST",
                    body: formData
                });

                drawQrBoxes(result.cards || [], result.frame_width || canvas.width, result.frame_height || canvas.height);

                if (typeof result.processing_ms === "number") {
                    const scanTime = document.getElementById("lastScanTime");

                    if (scanTime) {
                        scanTime.textContent =
                            `${result.processing_ms} ms/frame`;
                    }
                }

                if (Array.isArray(result.results)) {
                    result.results.forEach(processScanResult);
                }

                if (Array.isArray(result.results) && result.results.length > 0) {
                    await updateProgress();
                }

                if (!scanning) return;

                if (result.status === "no_question") {
                    setCameraStatus(
                        "No question is active. Start a test before scanning answers.",
                        true
                    );

                } else if (result.status === "ok") {
                    setCameraStatus(
                        result.results.length
                            ? `${result.detected} scan result(s) processed.`
                            : "Camera live · Looking for student QR cards…",
                        true
                    );
                }
            }

        } catch (error) {
            setCameraStatus(`Scanner error: ${error.message}`, true);
            addLog(error.message, "scan-error");

        } finally {
            scanBusy = false;

            if (scanning) {
                scanTimer = window.setTimeout(scanFrame, scanInterval);
            }
        }
    }

    function showCameraSettings(track) {
        const settings = track.getSettings();

        const width = settings.width || video.videoWidth;
        const height = settings.height || video.videoHeight;

        const resolution = document.getElementById("cameraResolution");
        const facing = document.getElementById("cameraFacing");

        if (resolution) {
            resolution.textContent =
                width && height ? `${width} × ${height}` : "Unavailable";
        }

        if (facing) {
            facing.textContent =
                settings.facingMode === "environment"
                    ? "Rear camera"
                    : settings.facingMode === "user"
                        ? "Front camera"
                        : "Rear camera preferred";
        }

        const capabilities = track.getCapabilities
            ? track.getCapabilities()
            : {};

        const zoom = capabilities.zoom;

        if (
            zoom &&
            typeof zoom.min === "number" &&
            typeof zoom.max === "number"
        ) {
            zoomControl.min = zoom.min;
            zoomControl.max = zoom.max;
            zoomControl.step = zoom.step || 0.1;
            zoomControl.value = settings.zoom || zoom.min;
            zoomControl.disabled = false;

            zoomLabel.textContent =
                `${Number(zoomControl.value).toFixed(1)}×`;

        } else {
            zoomControl.disabled = true;
            zoomLabel.textContent = "Not supported";
        }

        if (
            capabilities.focusMode &&
            capabilities.focusMode.includes("continuous")
        ) {
            track.applyConstraints({
                advanced: [{ focusMode: "continuous" }]
            }).catch(error => {
                addLog(
                    `Continuous autofocus unavailable: ${error.message}`,
                    "scan-error"
                );
            });
        }
    }

    async function applyCameraZoom() {
        const track = cameraStream && cameraStream.getVideoTracks()[0];

        if (!track || zoomControl.disabled) return;

        try {
            await track.applyConstraints({
                advanced: [{ zoom: Number(zoomControl.value) }]
            });

            const settings = track.getSettings();

            zoomLabel.textContent =
                `${Number(settings.zoom || zoomControl.value).toFixed(1)}×`;

        } catch (error) {
            const settings = track.getSettings();

            zoomControl.value = settings.zoom || zoomControl.min;

            zoomLabel.textContent =
                `${Number(zoomControl.value).toFixed(1)}× · unavailable`;

            addLog(
                `Camera zoom could not be applied: ${error.message}`,
                "scan-error"
            );
        }
    }

    async function startCamera() {
        if (scanning) return;

        if (!navigator.mediaDevices?.getUserMedia) {
            setCameraStatus(
                "Camera access unavailable. Use HTTPS or localhost.",
                false
            );
            return;
        }

        try {
            setCameraStatus("Requesting camera permission...", false);

            if (!cameraStream) {
                cameraStream = await navigator.mediaDevices.getUserMedia({
                    video: {
                        facingMode: { ideal: "environment" },
                        width: { ideal: 1920 },
                        height: { ideal: 1080 },
                        frameRate: { ideal: 30 }
                    },
                    audio: false
                });

                video.srcObject = cameraStream;
                await video.play();

                showCameraSettings(cameraStream.getVideoTracks()[0]);
            }

            await updateSession();

            if (!cameraStream) return;

            scanning = true;

            startButton.disabled = true;
            startButton.textContent = "Scanning...";

            stopButton.disabled = false;

            setCameraStatus(
                "Scanning active. Looking for student QR cards...",
                true
            );

            scanFrame();

            if (!sessionTimer) {
                sessionTimer = window.setInterval(updateSession, 2500);
            }

        } catch (error) {
            stopCamera();

            setCameraStatus(
                `Unable to start camera: ${error.message}`,
                false
            );

            addLog(error.message, "scan-error");
        }
    }

    function stopCamera() {
        scanning = false;

        window.clearTimeout(scanTimer);
        window.clearInterval(sessionTimer);

        scanTimer = null;
        sessionTimer = null;

        if (cameraStream) {
            cameraStream.getTracks().forEach(track => track.stop());
        }

        cameraStream = null;
        video.srcObject = null;
        clearQrBoxes();

        const resolution = document.getElementById("cameraResolution");
        const facing = document.getElementById("cameraFacing");

        if (resolution) resolution.textContent = "—";
        if (facing) facing.textContent = "Rear camera preferred";

        zoomControl.disabled = true;
        zoomLabel.textContent = "Not supported";

        startButton.disabled = false;
        startButton.textContent = "Start Scanner";

        stopButton.disabled = true;

        setCameraStatus("Camera stopped.", false);
    }

    async function nextQuestion() {
        if (!context || !context.test || !context.test.id) {
            setCameraStatus("No active test. Start a test first.", scanning);
            return;
        }

        const isFinalQuestion =
            Number(context.test.current_position || 0) >=
            Number(context.test.question_count || 0);

        if (isFinalQuestion &&
            !window.confirm("Finish this test? No further responses will be accepted.")
        ) return;

        if (nextQuestionButton) {
            nextQuestionButton.disabled = true;
            nextQuestionButton.textContent = "Loading...";
        }

        try {
            if (isFinalQuestion) {
                await api(`/api/tests/${context.test.id}/finish`, {
                    method: "POST"
                });
                stopCamera();
                await updateSession();
                addLog("Test finished. Responses saved.", "scan-success");
                setCameraStatus("Test completed.", false);
            } else {
                await api(`/api/tests/${context.test.id}/next`, {
                    method: "POST"
                });
                await updateSession();
                addLog("Moved to the next question.", "scan-success");
                setCameraStatus(
                    scanning
                        ? "Next question is active. Camera scanning continues..."
                        : "Next question is active. Start the scanner to continue.",
                    scanning
                );
            }
        } catch (error) {
            setCameraStatus(
                `Unable to ${isFinalQuestion ? "finish test" : "move to next question"}: ${error.message}`,
                scanning
            );
            addLog(error.message, "scan-error");
        } finally {
            if (nextQuestionButton && context && context.test) {
                nextQuestionButton.disabled = false;
                nextQuestionButton.textContent =
                    isFinalQuestion ? "Finish Test" : "Next Question →";
            }
        }
    }

startButton.addEventListener("click", startCamera);
stopButton.addEventListener("click", stopCamera);
zoomControl.addEventListener("change", applyCameraZoom);

if (nextQuestionButton) {
    nextQuestionButton.addEventListener("click", nextQuestion);
}

    window.addEventListener("pagehide", stopCamera);

    stopButton.disabled = true;

    updateSession();

})();
