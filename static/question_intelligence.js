
"use strict";

(() => {
    const byId = id => document.getElementById(id);

    const escapeHtml = value =>
        String(value ?? "").replace(/[&<>"']/g, char => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;"
        })[char]);

    function showMessage(message, type = "info") {
        const element = byId("intelligenceMessage");
        element.textContent = message;
        element.className = message ? `message ${type}` : "message";
    }

    function getPercentage(value, total) {
        return total ? (value / total) * 100 : 0;
    }

    // 1. Draw A/B/C/D answer distribution bars
    function createAnswerChart(question) {
        const options = ["A", "B", "C", "D"];
        const counts = question.option_distribution || {};
        const total = Number(question.total_responses) || 0;

        return `
            <div class="distribution-item">
                <h3>${escapeHtml(question.question_text)}</h3>

                ${options.map(option => {
                    const count = Number(counts[option]) || 0;
                    const percentage = getPercentage(count, total);

                    return `
                        <div class="answer-bar-row">
                            <strong>${option}</strong>

                            <div class="answer-bar-track">
                                <div class="answer-bar-fill"
                                     style="width: ${percentage}%">
                                </div>
                            </div>

                            <span>
                                ${count} (${percentage.toFixed(1)}%)
                            </span>
                        </div>
                    `;
                }).join("")}

            </div>
        `;
    }

    // 2. Show correct and incorrect percentages
    function createAccuracyAnalysis(questions) {
        if (!questions.length) {
            return "<p>No question data available.</p>";
        }

        return questions.map(question => {
            const total = Number(question.total_responses) || 0;
            const correct = Number(question.correct) || 0;
            const incorrect = Number(question.incorrect) || 0;

            const correctPercentage =
                getPercentage(correct, total);

            const incorrectPercentage =
                getPercentage(incorrect, total);

            return `
                <div class="accuracy-item">
                    <h3>${escapeHtml(question.question_text)}</h3>

                    <p class="correct-text">
                        Correct: ${correctPercentage.toFixed(1)}%
                    </p>

                    <div class="accuracy-track">
                        <div class="correct-fill"
                             style="width: ${correctPercentage}%">
                        </div>
                    </div>

                    <p class="incorrect-text">
                        Incorrect: ${incorrectPercentage.toFixed(1)}%
                    </p>

                    <div class="accuracy-track">
                        <div class="incorrect-fill"
                             style="width: ${incorrectPercentage}%">
                        </div>
                    </div>
                </div>
            `;
        }).join("");
    }

    // 3. Generate automatic teacher suggestions
    function createSuggestions(questions) {
        const container = byId("intelligenceSuggestions");

        const answeredQuestions = questions.filter(
            question => Number(question.total_responses) > 0
        );

        if (!answeredQuestions.length) {
            container.innerHTML =
                "<p>No student responses available yet.</p>";
            return;
        }

        const suggestions = answeredQuestions.map(question => {
            const total = Number(question.total_responses) || 0;
            const incorrect = Number(question.incorrect) || 0;
            const accuracy = Number(question.accuracy_percentage) || 0;
            const wrongOption = question.most_common_wrong_option;

            if (total < 5) {
                return {
                    type: "info",
                    title: "Collect more responses",
                    message:
                        `"${escapeHtml(question.question_text)}" has only ${total} response(s). Collect at least 5 responses for a more reliable difficulty estimate.`
                };
            }

            if (accuracy < 50) {
                return {
                    type: "danger",
                    title: "Needs revision",
                    message:
                        `"${escapeHtml(question.question_text)}": ${((incorrect / total) * 100).toFixed(1)}% of students answered incorrectly. Review this question and explain the concept again.`
                        + (wrongOption
                            ? ` Option ${escapeHtml(wrongOption)} was the most common wrong answer.`
                            : "")
                };
            }

            if (accuracy < 80) {
                return {
                    type: "warning",
                    title: "Needs attention",
                    message:
                        `"${escapeHtml(question.question_text)}": ${accuracy.toFixed(1)}% accuracy. Give students additional practice on this question.`
                };
            }

            return {
                type: "success",
                title: "Good performance",
                message:
                    `"${escapeHtml(question.question_text)}": ${accuracy.toFixed(1)}% accuracy. Students performed well on this question.`
            };
        });

        container.innerHTML = suggestions.map(suggestion => `
            <div class="suggestion-card ${suggestion.type}">
                <strong>${suggestion.title}</strong>
                <p>${suggestion.message}</p>
            </div>
        `).join("");
    }

    // 4. Display question performance table and summary
    function displayQuestions(questions) {
        const totalQuestions = questions.length;

        const totalResponses = questions.reduce(
            (sum, question) =>
                sum + Number(question.total_responses || 0), 0
        );

        const totalCorrect = questions.reduce(
            (sum, question) =>
                sum + Number(question.correct || 0), 0
        );

        const averageAccuracy = totalResponses
            ? (totalCorrect / totalResponses) * 100
            : 0;

        const attentionCount = questions.filter(question =>
            Number(question.total_responses) >= 5 &&
            Number(question.accuracy_percentage) < 50
        ).length;

        byId("totalQuestions").textContent = totalQuestions;
        byId("totalResponses").textContent = totalResponses;
        byId("averageAccuracy").textContent =
            `${averageAccuracy.toFixed(1)}%`;
        byId("attentionCount").textContent = attentionCount;

        byId("intelligenceRows").innerHTML = questions.length
            ? questions.map(question => {
                const total = Number(question.total_responses) || 0;
                const accuracy =
                    Number(question.accuracy_percentage) || 0;

                const needsAttention =
                    total >= 5 && accuracy < 50;

                return `
                    <tr class="${needsAttention ? "question-attention" : ""}">
                        <td>${escapeHtml(question.question_text)}</td>
                        <td>${total}</td>
                        <td>${Number(question.correct) || 0}</td>
                        <td>${Number(question.incorrect) || 0}</td>
                        <td>${accuracy}%</td>
                        <td>${escapeHtml(question.difficulty)}</td>
                        <td>
                            ${question.most_common_wrong_option
                                ? `${escapeHtml(question.most_common_wrong_option)}
                                   (${Number(question.most_common_wrong_option_count)} responses)`
                                : "No wrong answers recorded"}
                        </td>
                    </tr>
                `;
            }).join("")
            : `<tr><td colspan="7">No questions found.</td></tr>`;

        byId("answerDistribution").innerHTML = questions.length
            ? questions.map(createAnswerChart).join("")
            : "<p>No answer data available.</p>";

        byId("accuracyAnalysis").innerHTML =
            createAccuracyAnalysis(questions);

        createSuggestions(questions);
    }

    // 5. Load analytics from Flask API
    async function loadIntelligence() {
        showMessage("Loading question analytics...");

        try {
            const response =
                await fetch("/api/question-intelligence");

            const data = await response.json();

            if (!response.ok || !data.success) {
                throw new Error(
                    data.error || "Unable to load analytics."
                );
            }

            displayQuestions(data.questions || []);

            showMessage(
                "Question analysis updated successfully.",
                "info"
            );

        } catch (error) {
            showMessage(error.message, "error");
        }
    }

    byId("refreshIntelligence").addEventListener(
        "click",
        loadIntelligence
    );

    loadIntelligence();
})();
