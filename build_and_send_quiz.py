"""Build an interactive daily 10-word HTML quiz from JSON and email it via Gmail SMTP."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from email.message import EmailMessage
import html
import json
import os
from pathlib import Path
import shutil
import smtplib
import ssl
from typing import Any
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
QUIZZES_DIR = BASE_DIR / "quizzes"
SMTP_CONFIG_PATH = BASE_DIR / "smtp_config.json"
SCHEDULE_CONFIG_PATH = BASE_DIR / "schedule_config.json"
USED_WORDS_PATH = BASE_DIR / "used_words.json"

ALLOWED_DIFFICULTIES = ("Beginner", "Intermediate", "Advanced", "Expert")
REQUIRED_DIFFICULTIES = ("Intermediate", "Advanced", "Expert")
ALLOWED_TYPES = ("mcq", "fill_blank")
REQUIRED_TYPES = ("mcq",)
REQUIRED_TENSES = (
    "Simple Present",
    "Present Continuous",
    "Present Perfect",
    "Present Perfect Continuous",
    "Simple Past",
    "Past Continuous",
    "Past Perfect",
    "Past Perfect Continuous",
    "Simple Future",
    "Future Continuous",
    "Future Perfect",
    "Future Perfect Continuous",
)

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__PAGE_TITLE__</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-2: #273449;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-strong: #0284c7;
      --success: #22c55e;
      --success-bg: rgba(34, 197, 94, 0.14);
      --danger: #ef4444;
      --danger-bg: rgba(239, 68, 68, 0.14);
      --warn: #f59e0b;
      --warn-bg: rgba(245, 158, 11, 0.14);
      --beginner: #10b981;
      --intermediate: #3b82f6;
      --advanced: #a855f7;
      --expert: #f97316;
    }

    * { box-sizing: border-box; }

    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: linear-gradient(160deg, #0b1120 0%, #0f172a 55%, #172554 100%);
      color: var(--text);
      min-height: 100vh;
      line-height: 1.55;
      padding: 24px 16px 64px;
    }

    .container {
      max-width: 920px;
      margin: 0 auto;
    }

    .hero {
      background: rgba(30, 41, 59, 0.92);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 26px 28px;
      margin-bottom: 20px;
      box-shadow: 0 18px 40px rgba(0, 0, 0, 0.28);
    }

    .hero-top {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 10px;
    }

    .brand {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-size: 13px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--accent);
      background: rgba(56, 189, 248, 0.12);
      padding: 5px 12px;
      border-radius: 999px;
      border: 1px solid rgba(56, 189, 248, 0.3);
    }

    .date-pill {
      font-size: 13px;
      color: var(--muted);
      background: var(--surface-2);
      padding: 5px 12px;
      border-radius: 999px;
      border: 1px solid var(--border);
    }

    h1 {
      margin: 6px 0 8px;
      font-size: clamp(22px, 3.2vw, 30px);
      line-height: 1.25;
    }

    .subtitle {
      margin: 0;
      color: var(--muted);
      font-size: 15px;
    }

    .progress-wrap {
      margin-top: 18px;
    }

    .progress-meta {
      display: flex;
      justify-content: space-between;
      font-size: 13px;
      color: var(--muted);
      margin-bottom: 6px;
    }

    .progress-track {
      height: 10px;
      background: #0b1220;
      border-radius: 999px;
      overflow: hidden;
      border: 1px solid var(--border);
    }

    .progress-fill {
      height: 100%;
      width: 0%;
      background: linear-gradient(90deg, #38bdf8, #818cf8);
      transition: width 0.25s ease;
    }

    .question-card {
      background: rgba(30, 41, 59, 0.92);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 22px 24px;
      margin-bottom: 16px;
      transition: border-color 0.2s ease;
    }

    .question-card.answered {
      border-color: rgba(56, 189, 248, 0.45);
    }

    .q-header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 12px;
    }

    .q-num {
      font-weight: 700;
      font-size: 14px;
      color: var(--accent);
    }

    .badges {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }

    .badge {
      font-size: 12px;
      font-weight: 600;
      padding: 3px 10px;
      border-radius: 999px;
      border: 1px solid transparent;
    }

    .badge-Beginner { color: #6ee7b7; background: rgba(16, 185, 129, 0.14); border-color: rgba(16, 185, 129, 0.35); }
    .badge-Intermediate { color: #93c5fd; background: rgba(59, 130, 246, 0.14); border-color: rgba(59, 130, 246, 0.35); }
    .badge-Advanced { color: #d8b4fe; background: rgba(168, 85, 247, 0.14); border-color: rgba(168, 85, 247, 0.35); }
    .badge-Expert { color: #fdba74; background: rgba(249, 115, 22, 0.14); border-color: rgba(249, 115, 22, 0.35); }
    .badge-type { color: #cbd5e1; background: var(--surface-2); border-color: var(--border); }

    .q-prompt {
      font-size: 16.5px;
      font-weight: 500;
      margin: 0 0 16px;
      color: var(--text);
    }

    .options-list {
      display: grid;
      gap: 10px;
    }

    .option-label {
      display: flex;
      align-items: flex-start;
      gap: 12px;
      padding: 12px 14px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 12px;
      cursor: pointer;
      transition: background 0.15s ease, border-color 0.15s ease;
    }

    .option-label:hover {
      border-color: var(--accent);
      background: #2d3d56;
    }

    .option-label input[type="radio"] {
      margin-top: 4px;
      accent-color: var(--accent);
      transform: scale(1.15);
      cursor: pointer;
    }

    .fill-wrap {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }

    .meaning-hint {
      font-size: 13.5px;
      color: #bae6fd;
      background: rgba(56, 189, 248, 0.1);
      border: 1px solid rgba(56, 189, 248, 0.28);
      border-radius: 10px;
      padding: 8px 12px;
    }

    .fill-input {
      width: 100%;
      padding: 12px 14px;
      font-size: 16px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: #0f172a;
      color: var(--text);
      outline: none;
      transition: border-color 0.15s ease;
    }

    .fill-input:focus {
      border-color: var(--accent);
    }

    .hint-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }

    .btn-ghost {
      background: transparent;
      color: var(--accent);
      border: 1px solid rgba(56, 189, 248, 0.4);
      padding: 6px 12px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }

    .btn-ghost:hover {
      background: rgba(56, 189, 248, 0.12);
    }

    .hint-text {
      font-size: 13px;
      color: var(--muted);
    }

    .actions-bar {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-top: 22px;
      padding: 18px 22px;
      background: rgba(30, 41, 59, 0.95);
      border: 1px solid var(--border);
      border-radius: 16px;
    }

    .btn-primary {
      background: linear-gradient(135deg, #0ea5e9, #6366f1);
      color: #fff;
      border: none;
      padding: 13px 26px;
      border-radius: 12px;
      font-size: 15.5px;
      font-weight: 700;
      cursor: pointer;
      box-shadow: 0 8px 22px rgba(14, 165, 233, 0.28);
    }

    .btn-primary:hover {
      filter: brightness(1.08);
    }

    .btn-secondary {
      background: var(--surface-2);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 11px 18px;
      border-radius: 12px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
    }

    .btn-secondary:hover {
      border-color: var(--accent);
    }

    .hidden {
      display: none !important;
    }

    .results-section {
      margin-top: 32px;
    }

    .score-banner {
      background: rgba(30, 41, 59, 0.96);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 26px 28px;
      margin-bottom: 22px;
    }

    .score-top {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      margin-bottom: 18px;
    }

    .score-big {
      font-size: clamp(30px, 5vw, 44px);
      font-weight: 800;
      color: var(--accent);
      line-height: 1.1;
    }

    .breakdown-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 12px;
    }

    .stat-box {
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px;
    }

    .stat-label {
      font-size: 12px;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }

    .stat-val {
      font-size: 18px;
      font-weight: 700;
      margin-top: 4px;
    }

    .section-title {
      font-size: 21px;
      margin: 28px 0 14px;
      display: flex;
      align-items: center;
      gap: 10px;
    }

    .review-card {
      background: rgba(30, 41, 59, 0.94);
      border: 1px solid var(--border);
      border-left-width: 5px;
      border-radius: 14px;
      padding: 18px 20px;
      margin-bottom: 14px;
    }

    .review-card.status-correct { border-left-color: var(--success); }
    .review-card.status-incorrect { border-left-color: var(--danger); }
    .review-card.status-skipped { border-left-color: var(--warn); }

    .status-pill {
      font-size: 12px;
      font-weight: 700;
      padding: 3px 10px;
      border-radius: 999px;
      text-transform: uppercase;
    }

    .status-pill.correct { color: #86efac; background: var(--success-bg); }
    .status-pill.incorrect { color: #fca5a5; background: var(--danger-bg); }
    .status-pill.skipped { color: #fcd34d; background: var(--warn-bg); }

    .answer-compare {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px;
      margin: 12px 0;
    }

    .compare-box {
      background: #0f172a;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
    }

    .compare-box small {
      display: block;
      color: var(--muted);
      font-size: 11.5px;
      margin-bottom: 4px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }

    .compare-val {
      font-weight: 600;
      font-size: 15px;
      word-break: break-word;
    }

    .word-meta {
      font-size: 14px;
      color: #cbd5e1;
      background: var(--surface-2);
      border-radius: 10px;
      padding: 10px 12px;
      margin-top: 8px;
    }

    .tenses-word-card {
      background: rgba(30, 41, 59, 0.94);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 20px 22px;
      margin-bottom: 18px;
    }

    .tenses-word-head {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: baseline;
      gap: 10px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 12px;
      margin-bottom: 14px;
    }

    .tenses-word-title {
      font-size: 20px;
      font-weight: 800;
      color: var(--accent);
      margin: 0;
    }

    .tenses-word-meaning {
      color: var(--muted);
      font-size: 14px;
    }

    .tense-groups {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
      gap: 14px;
    }

    .tense-group {
      background: #0f172a;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px;
    }

    .tense-group h4 {
      margin: 0 0 10px;
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--accent);
    }

    .tense-item {
      margin-bottom: 10px;
      font-size: 13.5px;
    }

    .tense-item:last-child {
      margin-bottom: 0;
    }

    .tense-name {
      display: block;
      font-size: 11.5px;
      font-weight: 700;
      color: var(--muted);
      margin-bottom: 2px;
    }

    .tense-sentence {
      color: var(--text);
    }

    @media print {
      body {
        background: #fff;
        color: #000;
        padding: 0;
      }
      .actions-bar, .hint-row, #quiz-form-wrap, .score-actions {
        display: none !important;
      }
      .hero, .score-banner, .review-card, .tenses-word-card, .tense-group, .compare-box, .stat-box, .word-meta {
        background: #fff !important;
        color: #000 !important;
        border-color: #cbd5e1 !important;
        box-shadow: none !important;
      }
      .tenses-word-title, .score-big, .tense-group h4, .brand {
        color: #0f172a !important;
      }
      .subtitle, .tense-name, .stat-label, .compare-box small, .tenses-word-meaning {
        color: #475569 !important;
      }
      .tense-sentence {
        color: #000 !important;
      }
    }
  </style>
</head>
<body>
  <div class="container">
    <header class="hero">
      <div class="hero-top">
        <span class="brand">Quizller Daily Vocabulary</span>
        <span class="date-pill" id="quiz-date"></span>
      </div>
      <h1 id="quiz-title"></h1>
      <p class="subtitle">10 Intermediate to Difficult MCQ vocabulary questions (Intermediate, Advanced &amp; Expert). Submit to view your full scorecard and all 12 tenses for every word.</p>
      <div class="progress-wrap">
        <div class="progress-meta">
          <span id="progress-label">0 of 10 answered</span>
          <span id="progress-pct">0%</span>
        </div>
        <div class="progress-track">
          <div class="progress-fill" id="progress-fill"></div>
        </div>
      </div>
    </header>

    <div id="quiz-form-wrap">
      <div id="questions-container"></div>
      <div class="actions-bar">
        <span id="submit-note" class="subtitle">Ready when you are — unanswered questions are marked as skipped.</span>
        <div style="display:flex; gap:10px; flex-wrap:wrap;">
          <button type="button" class="btn-secondary" id="clear-btn">Clear Answers</button>
          <button type="button" class="btn-primary" id="submit-btn">Submit Test &amp; View Answers</button>
        </div>
      </div>
    </div>

    <section id="results-section" class="results-section hidden">
      <div class="score-banner">
        <div class="score-top">
          <div>
            <div class="stat-label">Your Scorecard</div>
            <div class="score-big" id="score-big">0 / 10 (0%)</div>
            <div class="subtitle" id="score-summary"></div>
          </div>
          <div class="score-actions" style="display:flex; gap:10px; flex-wrap:wrap;">
            <a class="btn-secondary" id="whatsapp-btn" href="#" target="_blank" rel="noopener noreferrer" style="text-decoration:none; display:inline-flex; align-items:center;">Share on WhatsApp</a>
            <button type="button" class="btn-secondary" id="copy-score-btn">Copy Score</button>
            <button type="button" class="btn-secondary hidden" id="share-btn">Share…</button>
            <button type="button" class="btn-secondary" id="retake-btn">Retake Quiz</button>
            <button type="button" class="btn-primary" id="print-btn">Print / Save PDF</button>
          </div>
        </div>
        <div class="breakdown-grid" id="breakdown-grid"></div>
      </div>

      <h2 class="section-title">Answer Scorecard (Your Answer vs. Correct Answer)</h2>
      <div id="review-container"></div>

      <h2 class="section-title">All 12 Tenses — Example Sentences for All 10 Words</h2>
      <div id="tenses-container"></div>
    </section>
  </div>

  <script>
    const QUIZ_DATA = __QUIZ_JSON__;

    const TENSE_GROUPS = [
      {
        label: "Present Tenses",
        keys: ["Simple Present", "Present Continuous", "Present Perfect", "Present Perfect Continuous"]
      },
      {
        label: "Past Tenses",
        keys: ["Simple Past", "Past Continuous", "Past Perfect", "Past Perfect Continuous"]
      },
      {
        label: "Future Tenses",
        keys: ["Simple Future", "Future Continuous", "Future Perfect", "Future Perfect Continuous"]
      }
    ];

    const state = {
      answers: {},
      submitted: false,
      shareText: ""
    };

    function el(tag, className, text) {
      const node = document.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function normalizeAnswer(val) {
      return String(val || "")
        .trim()
        .replace(/\\s+/g, " ")
        .toLowerCase();
    }

    function updateProgress() {
      const total = QUIZ_DATA.questions.length;
      let answered = 0;
      for (const q of QUIZ_DATA.questions) {
        const val = state.answers[q.id];
        if (val && String(val).trim() !== "") {
          answered++;
        }
        const card = document.getElementById(`q-card-${q.id}`);
        if (card) {
          card.classList.toggle("answered", Boolean(val && String(val).trim() !== ""));
        }
      }
      const pct = total ? Math.round((answered / total) * 100) : 0;
      document.getElementById("progress-label").textContent = `${answered} of ${total} answered`;
      document.getElementById("progress-pct").textContent = `${pct}%`;
      document.getElementById("progress-fill").style.width = `${pct}%`;
    }

    function renderQuiz() {
      document.getElementById("quiz-date").textContent = QUIZ_DATA.date;
      document.getElementById("quiz-title").textContent = QUIZ_DATA.title;

      const container = document.getElementById("questions-container");
      container.innerHTML = "";

      QUIZ_DATA.questions.forEach((q, idx) => {
        const card = el("article", "question-card");
        card.id = `q-card-${q.id}`;

        const header = el("div", "q-header");
        const num = el("span", "q-num", `Question ${idx + 1} of ${QUIZ_DATA.questions.length}`);
        const badges = el("div", "badges");
        badges.appendChild(el("span", `badge badge-${q.difficulty}`, q.difficulty));
        badges.appendChild(el("span", "badge badge-type", q.type === "mcq" ? "MCQ" : "Fill in the Blank"));
        header.appendChild(num);
        header.appendChild(badges);
        card.appendChild(header);

        card.appendChild(el("p", "q-prompt", q.prompt));

        if (q.type === "mcq") {
          const list = el("div", "options-list");
          q.options.forEach((opt, optIdx) => {
            const label = el("label", "option-label");
            const radio = document.createElement("input");
            radio.type = "radio";
            radio.name = `question_${q.id}`;
            radio.value = opt;
            radio.checked = state.answers[q.id] === opt;
            radio.addEventListener("change", () => {
              state.answers[q.id] = opt;
              updateProgress();
            });
            const letter = String.fromCharCode(65 + optIdx);
            const span = el("span", "", `${letter}. ${opt}`);
            label.appendChild(radio);
            label.appendChild(span);
            list.appendChild(label);
          });
          card.appendChild(list);
        } else {
          const fillWrap = el("div", "fill-wrap");
          if (q.meaning) {
            const meaningHint = el(
              "div",
              "meaning-hint",
              `Hint (${q.part_of_speech}): ${q.meaning}`
            );
            fillWrap.appendChild(meaningHint);
          }

          const input = document.createElement("input");
          input.type = "text";
          input.className = "fill-input";
          input.placeholder = "Type the missing word here...";
          input.autocomplete = "off";
          input.spellcheck = false;
          input.value = state.answers[q.id] || "";
          input.addEventListener("input", (e) => {
            state.answers[q.id] = e.target.value;
            updateProgress();
          });
          fillWrap.appendChild(input);

          const hintRow = el("div", "hint-row");
          const hintBtn = el("button", "btn-ghost", "Show Letter Hint");
          hintBtn.type = "button";
          const hintText = el("span", "hint-text hidden");
          const cleanWord = String(q.correct_answer || "").trim();
          const firstChar = cleanWord ? cleanWord[0].toUpperCase() : "?";
          hintText.textContent = `Starts with "${firstChar}" • ${cleanWord.length} letters`;
          hintBtn.addEventListener("click", () => {
            const hidden = hintText.classList.toggle("hidden");
            hintBtn.textContent = hidden ? "Show Letter Hint" : "Hide Letter Hint";
          });
          hintRow.appendChild(hintBtn);
          hintRow.appendChild(hintText);
          fillWrap.appendChild(hintRow);
          card.appendChild(fillWrap);
        }

        container.appendChild(card);
      });

      updateProgress();
    }

    function isQuestionCorrect(q, userAnswer) {
      const normUser = normalizeAnswer(userAnswer);
      if (!normUser) return { status: "skipped", correct: false };
      const accepted = (q.accepted_answers && q.accepted_answers.length ? q.accepted_answers : [q.correct_answer])
        .map(normalizeAnswer);
      const isCorrect = accepted.includes(normUser);
      return { status: isCorrect ? "correct" : "incorrect", correct: isCorrect };
    }

    function buildShareSummary(score, total, pct, skipped, diffStats, resultsList) {
      const diffLine = Object.entries(diffStats)
        .map(([k, v]) => `${k}: ${v.correct}/${v.total}`)
        .join(" | ");
      const missed = resultsList.filter((r) => r.status !== "correct");
      const missedLines = missed.length
        ? [
            "",
            "Missed / Skipped:",
            ...missed.map((r) =>
              r.status === "skipped"
                ? `• Q${r.num} (${r.word}): Skipped (Ans: ${r.correct})`
                : `• Q${r.num} (${r.word}): Marked "${r.user}" (Ans: ${r.correct})`
            ),
          ]
        : ["", "Perfect score! All 10 words correct!"];

      const lines = [
        `Quizller Score — ${QUIZ_DATA.date}`,
        `Score: ${score}/${total} (${pct}%)`,
        `Correct: ${score} | Incorrect: ${total - score - skipped} | Skipped: ${skipped}`,
        `Breakdown: ${diffLine}`,
        ...missedLines,
      ];
      if (window.location.protocol.startsWith("http")) {
        lines.push("", window.location.href);
      }
      return lines.join("\\n");
    }

    function renderResults() {
      const total = QUIZ_DATA.questions.length;
      let score = 0;
      let skipped = 0;
      const diffStats = {};
      const typeStats = {};
      const resultsList = [];

      const reviewContainer = document.getElementById("review-container");
      reviewContainer.innerHTML = "";

      QUIZ_DATA.questions.forEach((q, idx) => {
        const rawUser = state.answers[q.id] || "";
        const trimmedUser = String(rawUser).trim();
        const res = isQuestionCorrect(q, trimmedUser);

        if (res.correct) score++;
        if (res.status === "skipped") skipped++;
        resultsList.push({
          num: idx + 1,
          word: q.word,
          status: res.status,
          user: trimmedUser,
          correct: q.correct_answer
        });

        if (!diffStats[q.difficulty]) diffStats[q.difficulty] = { correct: 0, total: 0 };
        diffStats[q.difficulty].total++;
        if (res.correct) diffStats[q.difficulty].correct++;

        const typeLabel = q.type === "mcq" ? "MCQs" : "Fill in the Blanks";
        if (!typeStats[typeLabel]) typeStats[typeLabel] = { correct: 0, total: 0 };
        typeStats[typeLabel].total++;
        if (res.correct) typeStats[typeLabel].correct++;

        const rCard = el("article", `review-card status-${res.status}`);
        const header = el("div", "q-header");
        const title = el("span", "q-num", `Q${idx + 1} • Word: ${q.word} (${q.part_of_speech})`);
        const badges = el("div", "badges");
        badges.appendChild(el("span", `badge badge-${q.difficulty}`, q.difficulty));
        badges.appendChild(el("span", "badge badge-type", q.type === "mcq" ? "MCQ" : "Fill in the Blank"));
        const statusLabel = res.status === "correct" ? "Correct" : res.status === "incorrect" ? "Incorrect" : "Skipped";
        badges.appendChild(el("span", `status-pill ${res.status}`, statusLabel));
        header.appendChild(title);
        header.appendChild(badges);
        rCard.appendChild(header);

        rCard.appendChild(el("p", "q-prompt", q.prompt));

        const compare = el("div", "answer-compare");
        const userBox = el("div", "compare-box");
        userBox.appendChild(el("small", "", "What You Marked / Typed"));
        userBox.appendChild(el("div", "compare-val", trimmedUser || "— (No answer submitted)"));

        const correctBox = el("div", "compare-box");
        correctBox.appendChild(el("small", "", "Correct Answer"));
        correctBox.appendChild(el("div", "compare-val", q.correct_answer));

        compare.appendChild(userBox);
        compare.appendChild(correctBox);
        rCard.appendChild(compare);

        const meta = el("div", "word-meta");
        meta.textContent = `Meaning: ${q.meaning} — ${q.explanation}`;
        rCard.appendChild(meta);

        reviewContainer.appendChild(rCard);
      });

      const pct = total ? Math.round((score / total) * 100) : 0;
      document.getElementById("score-big").textContent = `${score} / ${total} (${pct}%)`;
      document.getElementById("score-summary").textContent =
        `Correct: ${score} • Incorrect: ${total - score - skipped} • Skipped: ${skipped}`;

      const breakdownGrid = document.getElementById("breakdown-grid");
      breakdownGrid.innerHTML = "";
      for (const [label, st] of [...Object.entries(diffStats), ...Object.entries(typeStats)]) {
        const box = el("div", "stat-box");
        box.appendChild(el("div", "stat-label", label));
        box.appendChild(el("div", "stat-val", `${st.correct} / ${st.total}`));
        breakdownGrid.appendChild(box);
      }

      const tensesContainer = document.getElementById("tenses-container");
      tensesContainer.innerHTML = "";

      QUIZ_DATA.questions.forEach((q, idx) => {
        const wCard = el("article", "tenses-word-card");
        const wHead = el("div", "tenses-word-head");
        const left = el("div");
        left.appendChild(el("h3", "tenses-word-title", `${idx + 1}. ${q.word} (${q.part_of_speech})`));
        left.appendChild(el("div", "tenses-word-meaning", q.meaning));
        wHead.appendChild(left);
        wHead.appendChild(el("span", `badge badge-${q.difficulty}`, q.difficulty));
        wCard.appendChild(wHead);

        const groupsWrap = el("div", "tense-groups");
        for (const grp of TENSE_GROUPS) {
          const gBox = el("div", "tense-group");
          gBox.appendChild(el("h4", "", grp.label));
          for (const tenseName of grp.keys) {
            const item = el("div", "tense-item");
            item.appendChild(el("span", "tense-name", tenseName));
            item.appendChild(el("div", "tense-sentence", (q.tenses && q.tenses[tenseName]) || "—"));
            gBox.appendChild(item);
          }
          groupsWrap.appendChild(gBox);
        }
        wCard.appendChild(groupsWrap);
        tensesContainer.appendChild(wCard);
      });

      state.shareText = buildShareSummary(score, total, pct, skipped, diffStats, resultsList);
      const waBtn = document.getElementById("whatsapp-btn");
      if (waBtn) {
        waBtn.href = `https://wa.me/?text=${encodeURIComponent(state.shareText)}`;
      }

      document.getElementById("quiz-form-wrap").classList.add("hidden");
      const resultsEl = document.getElementById("results-section");
      resultsEl.classList.remove("hidden");
      resultsEl.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    document.getElementById("submit-btn").addEventListener("click", () => {
      const unanswered = QUIZ_DATA.questions.filter((q) => !String(state.answers[q.id] || "").trim()).length;
      if (unanswered > 0) {
        const ok = window.confirm(`You still have ${unanswered} unanswered question(s). Submit test anyway?`);
        if (!ok) return;
      }
      state.submitted = true;
      renderResults();
    });

    document.getElementById("clear-btn").addEventListener("click", () => {
      state.answers = {};
      renderQuiz();
    });

    document.getElementById("retake-btn").addEventListener("click", () => {
      state.answers = {};
      state.submitted = false;
      document.getElementById("results-section").classList.add("hidden");
      document.getElementById("quiz-form-wrap").classList.remove("hidden");
      renderQuiz();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    document.getElementById("print-btn").addEventListener("click", () => {
      window.print();
    });

    const copyScoreBtn = document.getElementById("copy-score-btn");
    copyScoreBtn.addEventListener("click", async () => {
      if (!state.shareText) return;
      try {
        await navigator.clipboard.writeText(state.shareText);
      } catch (_) {
        const ta = document.createElement("textarea");
        ta.value = state.shareText;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      copyScoreBtn.textContent = "Copied!";
      setTimeout(() => {
        copyScoreBtn.textContent = "Copy Score";
      }, 2000);
    });

    const shareBtn = document.getElementById("share-btn");
    if (typeof navigator.share === "function") {
      shareBtn.classList.remove("hidden");
      shareBtn.addEventListener("click", async () => {
        if (!state.shareText) return;
        try {
          await navigator.share({
            title: `Quizller Score — ${QUIZ_DATA.date}`,
            text: state.shareText
          });
        } catch (_) {}
      });
    }

    renderQuiz();
  </script>
</body>
</html>
"""


def validate_question(q: dict[str, Any], idx: int) -> None:
    """Validate a single question object's required fields, options, and all 12 tenses."""
    if not isinstance(q, dict):
        raise ValueError(f"Question {idx} must be an object.")

    required_keys = (
        "id",
        "word",
        "part_of_speech",
        "difficulty",
        "type",
        "prompt",
        "correct_answer",
        "meaning",
        "explanation",
        "tenses",
    )
    for key in required_keys:
        if key not in q or q[key] in (None, ""):
            raise ValueError(f"Question {idx} missing required field '{key}'.")

    diff = q["difficulty"]
    if diff not in ALLOWED_DIFFICULTIES:
        raise ValueError(f"Question {idx} invalid difficulty '{diff}'. Must be one of {ALLOWED_DIFFICULTIES}.")

    qtype = q["type"]
    if qtype not in ALLOWED_TYPES:
        raise ValueError(f"Question {idx} invalid type '{qtype}'. Must be one of {ALLOWED_TYPES}.")

    if qtype == "mcq":
        options = q.get("options")
        if not isinstance(options, list) or len(options) != 4:
            raise ValueError(f"Question {idx} (mcq) must have exactly 4 options.")
        if q["correct_answer"] not in options:
            raise ValueError(f"Question {idx} (mcq) correct_answer must exactly match one of options.")

    tenses = q["tenses"]
    if not isinstance(tenses, dict):
        raise ValueError(f"Question {idx} 'tenses' must be an object.")
    missing_tenses = [t for t in REQUIRED_TENSES if not str(tenses.get(t, "")).strip()]
    if missing_tenses:
        raise ValueError(f"Question {idx} ('{q['word']}') missing tenses: {missing_tenses}")


def validate_quiz_data(data: dict[str, Any]) -> None:
    """Ensure the quiz JSON contains 10 valid questions across all difficulties, types, and 12 tenses."""
    if not isinstance(data, dict):
        raise ValueError("Quiz JSON root must be an object.")
    for field in ("date", "title", "questions"):
        if field not in data:
            raise ValueError(f"Missing top-level field: {field}")

    questions = data["questions"]
    if not isinstance(questions, list) or len(questions) != 10:
        raise ValueError(f"Expected exactly 10 questions, got {len(questions) if isinstance(questions, list) else type(questions)}.")

    difficulties_seen = set()
    types_seen = set()
    words_seen = set()

    for idx, q in enumerate(questions, start=1):
        validate_question(q, idx)
        word_norm = str(q["word"]).strip().lower()
        if word_norm in words_seen:
            raise ValueError(f"Duplicate word in quiz: {q['word']}")
        words_seen.add(word_norm)
        difficulties_seen.add(q["difficulty"])
        types_seen.add(q["type"])

    missing_diffs = [d for d in REQUIRED_DIFFICULTIES if d not in difficulties_seen]
    if missing_diffs:
        raise ValueError(f"Quiz must include all difficulty levels; missing: {missing_diffs}")

    missing_types = [t for t in REQUIRED_TYPES if t not in types_seen]
    if missing_types:
        raise ValueError(f"Quiz must include required question types; missing: {missing_types}")


def render_quiz_html(data: dict[str, Any]) -> str:
    """Embed validated quiz JSON safely into the standalone HTML template."""
    safe_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page_title = html.escape(f"Quizller • {data['date']} • 10-Word Daily Test")
    return HTML_TEMPLATE.replace("__PAGE_TITLE__", page_title).replace("__QUIZ_JSON__", safe_json)


def update_used_words(data: dict[str, Any]) -> None:
    """Append today's 10 words to used_words.json without duplicating existing entries."""
    if USED_WORDS_PATH.exists():
        store = json.loads(USED_WORDS_PATH.read_text(encoding="utf-8"))
    else:
        store = {"used_words": []}

    existing = store.get("used_words", [])
    existing_lower = {str(w).strip().lower() for w in existing}
    for q in data["questions"]:
        word = str(q["word"]).strip()
        if word.lower() not in existing_lower:
            existing.append(word)
            existing_lower.add(word.lower())

    store["used_words"] = existing
    USED_WORDS_PATH.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def get_schedule_label() -> str:
    """Return a human-readable schedule label from schedule_config.json."""
    if not SCHEDULE_CONFIG_PATH.exists():
        return "9:00 PM Asia/Kolkata"
    cfg = json.loads(SCHEDULE_CONFIG_PATH.read_text(encoding="utf-8"))
    hour = int(cfg.get("hour", 21))
    minute = int(cfg.get("minute", 0))
    tz = cfg.get("timezone", "Asia/Kolkata")
    formatted = datetime(2026, 1, 1, hour, minute).strftime("%I:%M %p").lstrip("0")
    return f"{formatted} {tz}"


def render_archive_index() -> str:
    """Render a clean archive index.html listing all available daily quizzes."""
    entries: list[tuple[str, str]] = []
    if QUIZZES_DIR.exists():
        for html_file in sorted(QUIZZES_DIR.glob("quiz_*.html"), reverse=True):
            date_str = html_file.stem.removeprefix("quiz_")
            json_file = QUIZZES_DIR / f"{date_str}.json"
            title = f"Daily 10-Word Vocabulary Challenge — {date_str}"
            if json_file.exists():
                try:
                    meta = json.loads(json_file.read_text(encoding="utf-8"))
                    title = str(meta.get("title") or title)
                except Exception:
                    pass
            entries.append((date_str, title))

    items_html = "\n".join(
        f'''      <a class="quiz-link" href="quizzes/quiz_{html.escape(d)}.html">
        <span class="quiz-date">{html.escape(d)}</span>
        <span class="quiz-title">{html.escape(t)}</span>
        <span class="quiz-cta">Start Quiz →</span>
      </a>'''
        for d, t in entries
    )
    if not items_html:
        items_html = '<p class="empty">No quizzes published yet.</p>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Quizller — Daily 10-Word Vocabulary Archive</title>
  <style>
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: linear-gradient(160deg, #0b1120 0%, #0f172a 55%, #172554 100%);
      color: #f1f5f9;
      min-height: 100vh;
      padding: 32px 16px 64px;
    }}
    .wrap {{ max-width: 780px; margin: 0 auto; }}
    .header {{
      background: rgba(30, 41, 59, 0.92);
      border: 1px solid #334155;
      border-radius: 18px;
      padding: 26px 28px;
      margin-bottom: 20px;
    }}
    .brand {{
      display: inline-block;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #38bdf8;
      background: rgba(56, 189, 248, 0.12);
      padding: 4px 12px;
      border-radius: 999px;
      border: 1px solid rgba(56, 189, 248, 0.3);
    }}
    h1 {{ margin: 10px 0 6px; font-size: 28px; }}
    p {{ margin: 0; color: #94a3b8; }}
    .list {{ display: grid; gap: 12px; }}
    .quiz-link {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      text-decoration: none;
      color: #f1f5f9;
      background: rgba(30, 41, 59, 0.92);
      border: 1px solid #334155;
      border-radius: 14px;
      padding: 16px 20px;
      transition: border-color 0.15s ease, transform 0.15s ease;
    }}
    .quiz-link:hover {{ border-color: #38bdf8; transform: translateY(-1px); }}
    .quiz-date {{ font-size: 13px; font-weight: 700; color: #38bdf8; min-width: 96px; }}
    .quiz-title {{ flex: 1; font-weight: 600; }}
    .quiz-cta {{ font-size: 14px; font-weight: 700; color: #38bdf8; }}
    .empty {{ color: #94a3b8; text-align: center; padding: 24px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="header">
      <span class="brand">Quizller Daily Vocabulary</span>
      <h1>Daily 10-Word Tests</h1>
      <p>Select any quiz below to solve 10 Intermediate–Difficult MCQs and review your scorecard + all 12 tenses.</p>
    </header>
    <main class="list">
{items_html}
    </main>
  </div>
</body>
</html>
"""


def export_static_site(site_dir: Path) -> None:
    """Build index.html and copy only public HTML quiz files into site_dir."""
    index_path = BASE_DIR / "index.html"
    index_html = render_archive_index()
    index_path.write_text(index_html, encoding="utf-8")

    if site_dir.exists():
        shutil.rmtree(site_dir)
    site_quizzes_dir = site_dir / "quizzes"
    site_quizzes_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "index.html").write_text(index_html, encoding="utf-8")
    if QUIZZES_DIR.exists():
        for html_file in QUIZZES_DIR.glob("quiz_*.html"):
            shutil.copy2(html_file, site_quizzes_dir / html_file.name)


def build_email_html(
    data: dict[str, Any],
    attachment_name: str,
    quiz_url: str | None = None,
    archive_url: str | None = None,
) -> str:
    """Create a clean email body summarizing today's test without spoiling answers."""
    diff_counts = Counter(q["difficulty"] for q in data["questions"])
    type_counts = Counter(q["type"] for q in data["questions"])
    diff_summary = ", ".join(f"{d}: {diff_counts[d]}" for d in ALLOWED_DIFFICULTIES if diff_counts[d])
    type_parts = []
    if type_counts.get("mcq"):
        type_parts.append(f"{type_counts['mcq']} MCQs")
    if type_counts.get("fill_blank"):
        type_parts.append(f"{type_counts['fill_blank']} Fill in the Blanks")
    type_summary = " + ".join(type_parts) or "10 questions"
    schedule_label = html.escape(get_schedule_label())

    if quiz_url:
        safe_url = html.escape(quiz_url, quote=True)
        archive_block = ""
        if archive_url:
            safe_archive = html.escape(archive_url, quote=True)
            archive_block = f'<p style="margin: 12px 0 0; font-size: 13px;"><a href="{safe_archive}" style="color: #0284c7; text-decoration: none;">Browse all past Quizller tests →</a></p>'
        action_block = f"""
        <div style="margin: 22px 0; text-align: center;">
          <a href="{safe_url}" style="display: inline-block; background: #0284c7; color: #ffffff; text-decoration: none; font-weight: 700; font-size: 16px; padding: 14px 26px; border-radius: 10px;">Take Today's 10-Word Quiz →</a>
          <p style="margin: 10px 0 0; font-size: 12.5px; color: #64748b;">Direct link: <a href="{safe_url}" style="color: #0284c7;">{safe_url}</a></p>
          {archive_block}
        </div>
        """
    else:
        action_block = f"""
        <div style="background: #f1f5f9; border-left: 4px solid #0284c7; padding: 12px 14px; border-radius: 6px; margin: 16px 0;">
          <strong>How to take the test:</strong><br/>
          Download and open the attached <code>{html.escape(attachment_name)}</code> file in any browser, solve the 10 questions, and click <strong>Submit Test &amp; View Answers</strong>.
        </div>
        """

    return f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: 0 auto; color: #1e293b; line-height: 1.6;">
      <div style="background: #0f172a; color: #f8fafc; padding: 22px 24px; border-radius: 14px 14px 0 0;">
        <div style="font-size: 12px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #38bdf8;">Quizller Daily Vocabulary Agent</div>
        <h2 style="margin: 8px 0 4px; font-size: 22px;">{html.escape(data['title'])}</h2>
        <div style="color: #94a3b8; font-size: 14px;">Date: {html.escape(data['date'])}</div>
      </div>
      <div style="border: 1px solid #cbd5e1; border-top: none; border-radius: 0 0 14px 14px; padding: 22px 24px; background: #ffffff;">
        <p style="margin-top: 0;">Your daily <strong>10-word English vocabulary test</strong> is ready!</p>
        <ul style="padding-left: 20px; margin: 12px 0;">
          <li><strong>Questions:</strong> 10 total ({html.escape(type_summary)})</li>
          <li><strong>Difficulty Mix:</strong> {html.escape(diff_summary)}</li>
          <li><strong>After Submitting:</strong> Instant scorecard (your marked answer vs. correct answer), explanations, and <strong>all 12 tenses</strong> in example sentences for every word.</li>
        </ul>
        {action_block}
        <p style="color: #64748b; font-size: 13px; margin-bottom: 0;">Sent automatically by Quizller at {schedule_label}.</p>
      </div>
    </div>
    """.strip()


def load_smtp_config() -> dict[str, Any]:
    """Load SMTP settings from environment variables (CI) or smtp_config.json (local)."""
    env_sender = os.environ.get("SMTP_EMAIL", "").strip()
    env_password = os.environ.get("SMTP_PASSWORD", "").strip()
    env_recipient = os.environ.get("RECIPIENT_EMAIL", "").strip()
    if env_sender and env_password and env_recipient:
        return {
            "sender_email": env_sender,
            "smtp_password": env_password,
            "recipient_email": env_recipient,
            "app_name": os.environ.get("SMTP_APP_NAME", "Quizller"),
            "smtp_server": os.environ.get("SMTP_SERVER", "smtp.gmail.com"),
            "smtp_port": int(os.environ.get("SMTP_PORT", "465")),
        }

    if not SMTP_CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Missing {SMTP_CONFIG_PATH} and SMTP_EMAIL/SMTP_PASSWORD/RECIPIENT_EMAIL env vars are not set."
        )
    return json.loads(SMTP_CONFIG_PATH.read_text(encoding="utf-8"))


def send_quiz_email(
    data: dict[str, Any],
    html_path: Path,
    base_url: str | None = None,
) -> None:
    """Send the daily quiz email (with clickable link when base_url is provided, or HTML attachment)."""
    cfg = load_smtp_config()
    sender = cfg["sender_email"]
    recipient = cfg["recipient_email"]
    password = str(cfg["smtp_password"]).replace(" ", "")
    server_host = cfg.get("smtp_server", "smtp.gmail.com")
    port = int(cfg.get("smtp_port", 465))

    quiz_url: str | None = None
    archive_url: str | None = None
    if base_url and base_url.strip():
        clean_base = base_url.strip().rstrip("/")
        quiz_url = f"{clean_base}/quizzes/{html_path.name}"
        archive_url = f"{clean_base}/"

    msg = EmailMessage()
    msg["Subject"] = f"Quizller Daily 10-Word Test — {data['date']}"
    msg["From"] = f"{cfg.get('app_name', 'Quizller')} <{sender}>"
    msg["To"] = recipient

    if quiz_url:
        plain_text = (
            f"Your Quizller Daily 10-Word Test ({data['date']}) is ready!\n\n"
            f"Open your quiz here: {quiz_url}\n"
            f"Browse all quizzes: {archive_url}\n\n"
            "Complete the 10 questions (MCQs + Fill in the Blanks) and click "
            "'Submit Test & View Answers' to see your scorecard and all 12 tenses for each word.\n"
        )
    else:
        plain_text = (
            f"Your Quizller Daily 10-Word Test ({data['date']}) is attached as {html_path.name}.\n"
            "Open the attached HTML file in any browser, complete the 10 questions (MCQs + Fill in the Blanks),\n"
            "and click 'Submit Test & View Answers' to see your scorecard and all 12 tenses for each word.\n"
        )
    msg.set_content(plain_text)
    msg.add_alternative(
        build_email_html(data, html_path.name, quiz_url=quiz_url, archive_url=archive_url),
        subtype="html",
    )

    if not quiz_url:
        html_bytes = html_path.read_bytes()
        msg.add_attachment(html_bytes, maintype="text", subtype="html", filename=html_path.name)

    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(server_host, port, context=context, timeout=30) as smtp:
            smtp.login(sender, password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(server_host, port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            smtp.login(sender, password)
            smtp.send_message(msg)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and email the daily Quizller HTML test.")
    parser.add_argument("--quiz", type=Path, help="Path to the quiz JSON file. Defaults to quizzes/<today>.json.")
    parser.add_argument("--no-send", action="store_true", help="Render HTML and update used_words.json without emailing.")
    parser.add_argument("--send-only", action="store_true", help="Send email for an already-rendered quiz without rewriting files.")
    parser.add_argument("--base-url", help="Hosted GitHub Pages base URL so the email sends a direct quiz link instead of an attachment.")
    parser.add_argument("--site-dir", type=Path, help="Optional output directory to stage static GitHub Pages files (index.html + quizzes/*.html).")
    args = parser.parse_args()

    tz_name = "Asia/Kolkata"
    if SCHEDULE_CONFIG_PATH.exists():
        sched = json.loads(SCHEDULE_CONFIG_PATH.read_text(encoding="utf-8"))
        tz_name = str(sched.get("timezone", tz_name))

    today_local = datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    quiz_json_path = args.quiz if args.quiz else QUIZZES_DIR / f"{today_local}.json"

    if not quiz_json_path.exists():
        raise FileNotFoundError(f"Quiz JSON file not found: {quiz_json_path}")

    data = json.loads(quiz_json_path.read_text(encoding="utf-8"))
    validate_quiz_data(data)

    QUIZZES_DIR.mkdir(parents=True, exist_ok=True)
    html_out_path = QUIZZES_DIR / f"quiz_{data['date']}.html"

    if not args.send_only:
        html_out_path.write_text(render_quiz_html(data), encoding="utf-8")
        update_used_words(data)
        print(f"Rendered interactive quiz HTML: {html_out_path}")
        if args.site_dir:
            export_static_site(args.site_dir)
            print(f"Staged static site in: {args.site_dir}")
        else:
            (BASE_DIR / "index.html").write_text(render_archive_index(), encoding="utf-8")
    elif not html_out_path.exists():
        raise FileNotFoundError(f"Rendered HTML file not found for --send-only: {html_out_path}")

    if not args.no_send:
        send_quiz_email(data, html_out_path, base_url=args.base_url)
        print(f"Emailed quiz notification for {html_out_path.name} successfully.")
    else:
        print("Skipped sending email (--no-send specified).")


if __name__ == "__main__":
    main()
