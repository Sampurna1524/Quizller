"""Generate today's 10-word Quizller vocabulary JSON using the Gemini API."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

from build_and_send_quiz import (
    QUIZZES_DIR,
    REQUIRED_TENSES,
    SCHEDULE_CONFIG_PATH,
    USED_WORDS_PATH,
    validate_quiz_data,
)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")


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


def build_prompt(quiz_date: str, used_words: list[str], feedback: str | None = None) -> str:
    """Build a strict structured prompt for generating a 10-word daily quiz."""
    recent_block = ", ".join(used_words[-400:]) if used_words else "(none yet)"
    tenses_list = ", ".join(f'"{t}"' for t in REQUIRED_TENSES)
    retry_note = f"\n\nIMPORTANT FIX REQUIRED FROM PREVIOUS ATTEMPT:\n{feedback}" if feedback else ""

    return f"""
Generate a daily English vocabulary quiz for date {quiz_date}.
Return ONLY valid JSON matching this exact top-level schema:
{{
  "date": "{quiz_date}",
  "title": "Daily 10-Word Vocabulary Challenge — {quiz_date}",
  "questions": [ ... exactly 10 question objects ... ]
}}

Strict requirements:
1. Exactly 10 unique English words. Do NOT reuse any of these previously tested words:
   {recent_block}
2. Difficulty distribution across the 10 questions (Intermediate to Difficult only — do NOT use basic/Beginner words):
   - 3 questions with "difficulty": "Intermediate"
   - 4 questions with "difficulty": "Advanced"
   - 3 questions with "difficulty": "Expert"
3. Question type mix across the 10 questions (exact field values):
   - 5 questions with "type": "mcq"
     - Must include "options": array of exactly 4 distinct answer choices.
     - "correct_answer" must match one of the 4 "options" verbatim.
   - 5 questions with "type": "fill_blank"
     - "prompt" must be a natural sentence containing "_____" where the target word fits cleanly, with enough context so the word is unambiguous.
     - "meaning" is shown directly to the user as a hint, so write a clear, accurate definition that does NOT contain or reveal the target word itself.
     - "correct_answer" must be the exact target word (matching how it fits in the blank).
     - "accepted_answers" must be an array containing "correct_answer" (and any valid exact-case/inflection variants if applicable).
4. Each question object must include:
   - "id": integer 1 to 10
   - "word": base target vocabulary word (string)
   - "part_of_speech": e.g. "noun", "verb", "adjective", "adverb"
   - "difficulty": "Intermediate" | "Advanced" | "Expert"
   - "type": "mcq" | "fill_blank"
   - "prompt": question text
   - "options": 4 strings (for "mcq") or [] (for "fill_blank")
   - "correct_answer": string
   - "accepted_answers": array of strings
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


def check_no_repeats(data: dict, used_words: list[str]) -> None:
    """Ensure none of the generated words were previously tested."""
    used_lower = {w.lower() for w in used_words}
    repeated = [q["word"] for q in data["questions"] if str(q["word"]).strip().lower() in used_lower]
    if repeated:
        raise ValueError(f"Generated words already in used_words.json: {repeated}")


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

    models_to_try = [args.model] + [m for m in FALLBACK_MODELS if m != args.model]

    feedback: str | None = None
    last_err: Exception | None = None
    quiz_data: dict | None = None

    for model_name in models_to_try:
        transient_errors = 0
        for attempt in range(1, 6):
            prompt = build_prompt(quiz_date, used_words, feedback=feedback)
            try:
                print(f"Generating quiz with model '{model_name}' (attempt {attempt})...")
                candidate = call_gemini(prompt, api_key=api_key, model=model_name)
                candidate["date"] = quiz_date
                validate_quiz_data(candidate)
                check_no_repeats(candidate, used_words)
                quiz_data = candidate
                break
            except (ValueError, json.JSONDecodeError) as exc:
                last_err = exc
                feedback = f"Validation failed on previous output: {exc}"
                print(feedback)
            except Exception as exc:
                last_err = exc
                transient_errors += 1
                print(f"Model '{model_name}' attempt {attempt} transient error: {exc}")
                if transient_errors >= 2:
                    break
                time.sleep(5 * transient_errors)
        if quiz_data is not None:
            break

    if quiz_data is None:
        raise RuntimeError(f"Failed to generate a valid quiz across models {models_to_try}: {last_err}")

    QUIZZES_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(quiz_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_github_output("skipped", "false")
    print(f"Generated valid quiz JSON: {out_path}")


if __name__ == "__main__":
    main()
