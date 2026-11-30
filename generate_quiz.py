"""Generate today's 10-word Quizller vocabulary JSON using the Gemini API."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import random
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

from build_and_send_quiz import (
    QUIZZES_DIR,
    REQUIRED_TENSES,
    SCHEDULE_CONFIG_PATH,
    USED_WORDS_PATH,
    validate_question,
    validate_quiz_data,
)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")

QUIZ_BLUEPRINT: tuple[tuple[str, str], ...] = (
    ("Intermediate", "mcq"),
    ("Intermediate", "mcq"),
    ("Intermediate", "mcq"),
    ("Advanced", "mcq"),
    ("Advanced", "mcq"),
    ("Advanced", "mcq"),
    ("Advanced", "mcq"),
    ("Expert", "mcq"),
    ("Expert", "mcq"),
    ("Expert", "mcq"),
)

STARTING_LETTERS = list("ABCDEFGHIJKLMNOPRSTUVW")
VOCAB_DOMAINS = [
    "psychology and human behavior",
    "science and natural phenomena",
    "law, ethics, and governance",
    "literature, art, and criticism",
    "economics, trade, and strategy",
    "communication and rhetoric",
    "history, culture, and society",
    "philosophy and abstract reasoning",
    "medicine, health, and biology",
    "architecture, craft, and technology",
    "conflict, diplomacy, and leadership",
    "emotion, character, and attitude",
]


def get_timezone() -> str:
    """Read configured IANA timezone from schedule_config.json."""
    if SCHEDULE_CONFIG_PATH.exists():
        cfg = json.loads(SCHEDULE_CONFIG_PATH.read_text(encoding="utf-8"))
        return str(cfg.get("timezone", "Asia/Kolkata"))
    return "Asia/Kolkata"


def load_used_words() -> list[str]:
    """Load previously tested words from used_words.json."""
    if not USED_WORDS_PATH.exists():
        return []
    data = json.loads(USED_WORDS_PATH.read_text(encoding="utf-8"))
    return [str(w).strip() for w in data.get("used_words", []) if str(w).strip()]


def build_slot_assignments(missing_slots: list[int]) -> list[dict[str, str | int]]:
    """Assign varied starting letters and domains to each missing quiz slot."""
    letters = random.sample(STARTING_LETTERS, k=min(len(missing_slots), len(STARTING_LETTERS)))
    if len(letters) < len(missing_slots):
        letters.extend(random.choices(STARTING_LETTERS, k=len(missing_slots) - len(letters)))
    domains = random.sample(VOCAB_DOMAINS, k=min(len(missing_slots), len(VOCAB_DOMAINS)))
    if len(domains) < len(missing_slots):
        domains.extend(random.choices(VOCAB_DOMAINS, k=len(missing_slots) - len(domains)))

    assignments = []
    for idx, slot_idx in enumerate(missing_slots):
        diff, qtype = QUIZ_BLUEPRINT[slot_idx]
        assignments.append(
            {
                "slot": slot_idx + 1,
                "difficulty": diff,
                "type": qtype,
                "starting_letter": letters[idx],
                "domain": domains[idx],
            }
        )
    return assignments


def build_prompt(
    quiz_date: str,
    slots: list[dict[str, str | int]],
    banned_words: list[str],
    feedback: str | None = None,
) -> str:
    """Build a strict structured prompt for generating the requested vocabulary slots."""
    banned_block = ", ".join(sorted(banned_words)[-400:]) if banned_words else "(none yet)"
    tenses_list = ", ".join(f'"{t}"' for t in REQUIRED_TENSES)
    slot_lines = "\n".join(
        f'   - Item {i}: "difficulty": "{s["difficulty"]}", "type": "{s["type"]}", '
        f'word MUST start with letter "{s["starting_letter"]}", theme: {s["domain"]}'
        for i, s in enumerate(slots, start=1)
    )
    retry_note = f"\n\nIMPORTANT FIX REQUIRED FROM PREVIOUS ATTEMPT:\n{feedback}" if feedback else ""

    return f"""
Generate {len(slots)} English vocabulary quiz question(s) for date {quiz_date}.
Return ONLY valid JSON matching this exact top-level schema:
{{
  "questions": [ ... exactly {len(slots)} question object(s) ... ]
}}

Strict requirements:
1. BANNED WORDS — NEVER use any of these previously tested or rejected words (or simple variants of them):
   {banned_block}
2. Generate EXACTLY {len(slots)} unique English words matching these exact slot specifications (avoid cliché beginner words):
{slot_lines}
3. Question type rules (MCQs ONLY — no fill in the blanks):
   - Every question MUST have "type": "mcq".
   - Must include "options": array of exactly 4 distinct, plausible answer choices.
   - "correct_answer" must match one of the 4 "options" verbatim.
   - Vary MCQ styles across the quiz (meaning/definition questions, synonym/antonym questions, and choosing the best word for a context sentence).
4. Each question object must include:
   - "id": integer
   - "word": base target vocabulary word (string)
   - "part_of_speech": e.g. "noun", "verb", "adjective", "adverb"
   - "difficulty": exact slot difficulty ("Intermediate" | "Advanced" | "Expert")
   - "type": "mcq"
   - "prompt": clear MCQ question text
   - "options": array of 4 strings
   - "correct_answer": exact matching string from "options"
   - "accepted_answers": [correct_answer]
   - "meaning": clear, concise definition of the word
   - "explanation": 1-2 sentences explaining why the answer is correct and how the word is used
   - "tenses": object with ALL 12 exact keys: {tenses_list}
     Each value must be a natural, grammatically accurate example sentence using the target word (or an appropriate tense/grammatical form of it if it is a verb, or using the noun/adjective/adverb naturally in a sentence written in that tense).{retry_note}
""".strip()


def call_gemini(prompt: str, api_key: str, model: str) -> dict:
    """Call Gemini generateContent REST API and parse the JSON response."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.7,
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=75) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {err_text}") from exc

    candidates = body.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini API returned no candidates: {body}")
    parts = candidates[0].get("content", {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts).strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    return json.loads(text)


def absorb_valid_questions(
    candidate: dict,
    collected_by_slot: dict[int, dict],
    seen_words: set[str],
) -> tuple[list[str], list[str]]:
    """Keep every valid, non-repeated question that fits an unfilled blueprint slot."""
    questions = candidate.get("questions")
    if not isinstance(questions, list):
        raise ValueError("Response JSON 'questions' must be a list.")

    rejected_repeats: list[str] = []
    validation_errors: list[str] = []

    for idx, q in enumerate(questions, start=1):
        try:
            validate_question(q, idx)
        except ValueError as exc:
            validation_errors.append(str(exc))
            continue

        word_norm = str(q["word"]).strip().lower()
        if word_norm in seen_words:
            rejected_repeats.append(str(q["word"]).strip())
            continue

        matching_slot = next(
            (
                slot_idx
                for slot_idx, spec in enumerate(QUIZ_BLUEPRINT)
                if slot_idx not in collected_by_slot
                and spec == (q["difficulty"], q["type"])
            ),
            None,
        )
        if matching_slot is None:
            validation_errors.append(
                f"Question {idx} ('{q['word']}') has ({q['difficulty']}, {q['type']}) with no unfilled matching slot."
            )
            continue

        collected_by_slot[matching_slot] = q
        seen_words.add(word_norm)

    return rejected_repeats, validation_errors


def write_github_output(key: str, value: str) -> None:
    """Write a key=value pair to GITHUB_OUTPUT when running inside GitHub Actions."""
    output_file = os.environ.get("GITHUB_OUTPUT", "").strip()
    if output_file:
        with open(output_file, "a", encoding="utf-8") as fh:
            fh.write(f"{key}={value}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate daily Quizller quiz JSON via Gemini API.")
    parser.add_argument("--date", help="Override quiz date (YYYY-MM-DD). Defaults to today in configured timezone.")
    parser.add_argument("--model", default=os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL, help="Gemini model name.")
    parser.add_argument(
        "--skip-if-exists",
        action="store_true",
        help="Exit cleanly without calling Gemini if today's quiz JSON already exists.",
    )
    args = parser.parse_args()

    tz = ZoneInfo(get_timezone())
    quiz_date = args.date or datetime.now(tz).strftime("%Y-%m-%d")
    out_path = QUIZZES_DIR / f"{quiz_date}.json"

    if args.skip_if_exists and out_path.exists():
        print(f"Quiz for {quiz_date} already exists ({out_path}); skipping duplicate scheduled run.")
        write_github_output("skipped", "true")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY environment variable is required.")

    used_words = load_used_words()
    seen_words = {w.lower() for w in used_words}
    collected_by_slot: dict[int, dict] = {}
    models_to_try = [args.model] + [m for m in FALLBACK_MODELS if m != args.model]

    feedback: str | None = None
    last_err: Exception | None = None

    for model_name in models_to_try:
        transient_errors = 0
        for attempt in range(1, 6):
            missing_slots = [i for i in range(len(QUIZ_BLUEPRINT)) if i not in collected_by_slot]
            if not missing_slots:
                break

            slot_specs = build_slot_assignments(missing_slots)
            prompt = build_prompt(quiz_date, slot_specs, sorted(seen_words), feedback=feedback)
            try:
                print(
                    f"Generating {len(missing_slots)} slot(s) with '{model_name}' "
                    f"(attempt {attempt}, collected {len(collected_by_slot)}/10)..."
                )
                candidate = call_gemini(prompt, api_key=api_key, model=model_name)
                repeats, errs = absorb_valid_questions(candidate, collected_by_slot, seen_words)
                if len(collected_by_slot) == len(QUIZ_BLUEPRINT):
                    break
                notes = []
                if repeats:
                    notes.append(f"Rejected repeated words: {repeats}")
                if errs:
                    notes.append(f"Validation issues: {errs}")
                feedback = "; ".join(notes) or "Please fill the remaining slot(s) with the exact requested difficulty, type, and starting letter."
                print(f"Progress {len(collected_by_slot)}/10. {feedback}")
            except (ValueError, json.JSONDecodeError) as exc:
                last_err = exc
                feedback = f"Previous JSON output was invalid: {exc}"
                print(feedback)
            except Exception as exc:
                last_err = exc
                transient_errors += 1
                print(f"Model '{model_name}' attempt {attempt} transient error: {exc}")
                if transient_errors >= 3:
                    break
                time.sleep(5 * transient_errors)
        if len(collected_by_slot) == len(QUIZ_BLUEPRINT):
            break

    if len(collected_by_slot) != len(QUIZ_BLUEPRINT):
        raise RuntimeError(
            f"Only collected {len(collected_by_slot)}/10 valid questions across {models_to_try}: {last_err or feedback}"
        )

    ordered_questions = []
    for slot_idx in range(len(QUIZ_BLUEPRINT)):
        q = dict(collected_by_slot[slot_idx])
        q["id"] = slot_idx + 1
        ordered_questions.append(q)

    quiz_data = {
        "date": quiz_date,
        "title": f"Daily 10-Word Vocabulary Challenge — {quiz_date}",
        "questions": ordered_questions,
    }
    validate_quiz_data(quiz_data)

    QUIZZES_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(quiz_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_github_output("skipped", "false")
    print(f"Generated valid quiz JSON: {out_path}")


if __name__ == "__main__":
    main()
