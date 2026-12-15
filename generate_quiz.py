"""Generate today's 30-question Quizller English quiz JSON using the Gemini API."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
import os
import random
import threading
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
FALLBACK_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
)
MAX_RETRY_ROUNDS = 3
ROUND_BACKOFF_SECONDS = (10, 20)
MAX_GENERATION_SECONDS = 180
MAX_DISCOVERED_MODELS = 3
REQUEST_TIMEOUT_SECONDS = 45
VOCAB_BATCH_SIZE = 5
PRACTICE_BATCH_SIZE = 10
EXCLUDED_MODEL_TOKENS = (
    "embedding",
    "imagen",
    "veo",
    "tts",
    "audio",
    "robotics",
    "computer-use",
    "deep-research",
    "aqa",
)

QUIZ_BLUEPRINT: tuple[tuple[str, str, str], ...] = (
    # 10 Vocabulary MCQs (with 12 tenses)
    ("vocabulary", "Intermediate", "mcq"),
    ("vocabulary", "Intermediate", "mcq"),
    ("vocabulary", "Intermediate", "mcq"),
    ("vocabulary", "Advanced", "mcq"),
    ("vocabulary", "Advanced", "mcq"),
    ("vocabulary", "Advanced", "mcq"),
    ("vocabulary", "Advanced", "mcq"),
    ("vocabulary", "Expert", "mcq"),
    ("vocabulary", "Expert", "mcq"),
    ("vocabulary", "Expert", "mcq"),
    # 5 Synonym MCQs
    ("synonym", "Intermediate", "mcq"),
    ("synonym", "Intermediate", "mcq"),
    ("synonym", "Advanced", "mcq"),
    ("synonym", "Advanced", "mcq"),
    ("synonym", "Expert", "mcq"),
    # 5 Error Spotting MCQs
    ("error_spotting", "Intermediate", "mcq"),
    ("error_spotting", "Intermediate", "mcq"),
    ("error_spotting", "Advanced", "mcq"),
    ("error_spotting", "Advanced", "mcq"),
    ("error_spotting", "Expert", "mcq"),
    # 5 One-Word Substitution MCQs
    ("one_word", "Intermediate", "mcq"),
    ("one_word", "Intermediate", "mcq"),
    ("one_word", "Advanced", "mcq"),
    ("one_word", "Advanced", "mcq"),
    ("one_word", "Expert", "mcq"),
    # 5 Idioms & Phrases MCQs
    ("idiom", "Intermediate", "mcq"),
    ("idiom", "Intermediate", "mcq"),
    ("idiom", "Advanced", "mcq"),
    ("idiom", "Advanced", "mcq"),
    ("idiom", "Expert", "mcq"),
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
GRAMMAR_TOPICS = [
    "subject-verb agreement (collective nouns, neither/nor, or intervening phrases)",
    "compound noun pluralization or possessive forms (e.g., fathers-in-law, passers-by)",
    "verb tense consistency or conditional sentences (subjunctive / mixed conditionals)",
    "prepositions, phrasal verbs, or fixed prepositional collocations",
    "pronoun case, relative pronouns (who/whom/which), or reflexive pronouns",
    "dangling or misplaced modifiers and parallel sentence structure",
    "comparatives, superlatives, or articles/determiners (fewer vs. less, little vs. a little)",
    "inversion after negative adverbials (scarcely/hardly/no sooner/seldom)",
]


def get_timezone() -> str:
    """Read configured IANA timezone from schedule_config.json."""
    if SCHEDULE_CONFIG_PATH.exists():
        cfg = json.loads(SCHEDULE_CONFIG_PATH.read_text(encoding="utf-8"))
        return str(cfg.get("timezone", "Asia/Kolkata"))
    return "Asia/Kolkata"


def load_used_items() -> dict[str, list[str]]:
    """Load previously tested words, idioms, and error-spotting keys from used_words.json."""
    if not USED_WORDS_PATH.exists():
        return {"words": [], "idioms": [], "errors": []}
    data = json.loads(USED_WORDS_PATH.read_text(encoding="utf-8"))
    return {
        "words": [str(w).strip() for w in data.get("used_words", []) if str(w).strip()],
        "idioms": [str(w).strip() for w in data.get("used_idioms", []) if str(w).strip()],
        "errors": [str(w).strip() for w in data.get("used_error_spotting", []) if str(w).strip()],
    }


def build_slot_assignments(missing_slots: list[int]) -> list[dict[str, str | int]]:
    """Assign varied starting letters, domains, and grammar topics to each missing quiz slot."""
    letters = random.sample(STARTING_LETTERS, k=min(len(missing_slots), len(STARTING_LETTERS)))
    if len(letters) < len(missing_slots):
        letters.extend(random.choices(STARTING_LETTERS, k=len(missing_slots) - len(letters)))

    domains = random.sample(VOCAB_DOMAINS, k=min(len(missing_slots), len(VOCAB_DOMAINS)))
    if len(domains) < len(missing_slots):
        domains.extend(random.choices(VOCAB_DOMAINS, k=len(missing_slots) - len(domains)))

    grammar_pool = random.sample(GRAMMAR_TOPICS, k=min(len(missing_slots), len(GRAMMAR_TOPICS)))
    if len(grammar_pool) < len(missing_slots):
        grammar_pool.extend(random.choices(GRAMMAR_TOPICS, k=len(missing_slots) - len(grammar_pool)))

    assignments = []
    for idx, slot_idx in enumerate(missing_slots):
        category, diff, qtype = QUIZ_BLUEPRINT[slot_idx]
        assignments.append(
            {
                "slot": slot_idx + 1,
                "category": category,
                "difficulty": diff,
                "type": qtype,
                "starting_letter": letters[idx],
                "domain": domains[idx],
                "grammar_topic": grammar_pool[idx],
            }
        )
    return assignments


def build_vocab_prompt(
    quiz_date: str,
    slots: list[dict[str, str | int]],
    banned_items: list[str],
    feedback: str | None = None,
) -> str:
    """Build a strict structured prompt for generating the vocabulary slots (with 12 tenses)."""
    banned_block = ", ".join(banned_items[-600:]) if banned_items else "(none yet)"
    tenses_list = ", ".join(f'"{t}"' for t in REQUIRED_TENSES)
    slot_lines = "\n".join(
        f'   - Item {i}: "category": "vocabulary", "difficulty": "{s["difficulty"]}", "type": "{s["type"]}", '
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
   - Every question MUST have "category": "vocabulary" and "type": "mcq".
   - Must include "options": array of exactly 4 distinct, plausible answer choices.
   - "correct_answer" must match one of the 4 "options" verbatim.
   - Vary MCQ styles across definitions/meanings and choosing the best word for a context sentence.
4. Each question object must include:
   - "id": integer
   - "category": "vocabulary"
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


def build_practice_prompt(
    quiz_date: str,
    slots: list[dict[str, str | int]],
    banned_items: list[str],
    feedback: str | None = None,
) -> str:
    """Build a strict structured prompt for synonym, error_spotting, one_word, and idiom slots."""
    banned_block = ", ".join(banned_items[-600:]) if banned_items else "(none yet)"

    slot_lines_list = []
    for i, s in enumerate(slots, start=1):
        cat = s["category"]
        if cat == "synonym":
            extra = f'target word MUST start with letter "{s["starting_letter"]}", theme: {s["domain"]}'
        elif cat == "one_word":
            extra = f'answer word MUST start with letter "{s["starting_letter"]}", theme: {s["domain"]}'
        elif cat == "error_spotting":
            extra = f'grammar focus: {s["grammar_topic"]}'
        else:
            extra = f'theme/register: {s["domain"]}'
        slot_lines_list.append(
            f'   - Item {i}: "category": "{cat}", "difficulty": "{s["difficulty"]}", "type": "{s["type"]}", {extra}'
        )
    slot_lines = "\n".join(slot_lines_list)
    retry_note = f"\n\nIMPORTANT FIX REQUIRED FROM PREVIOUS ATTEMPT:\n{feedback}" if feedback else ""

    return f"""
Generate {len(slots)} English quiz question(s) for date {quiz_date} across the requested categories.
Return ONLY valid JSON matching this exact top-level schema:
{{
  "questions": [ ... exactly {len(slots)} question object(s) ... ]
}}

Strict requirements:
1. BANNED ITEMS — NEVER reuse any of these previously tested words, idioms, or grammar keys (or simple variants):
   {banned_block}
2. Generate EXACTLY {len(slots)} unique questions matching these exact slot specifications:
{slot_lines}

3. Category-specific rules (ALL questions MUST have "type": "mcq", 4 distinct "options", and "correct_answer" verbatim in "options"):

   A) For "category": "synonym":
      - "word": the target word being tested (must NOT appear in "options").
      - "part_of_speech": e.g. "noun", "verb", "adjective", "adverb".
      - "prompt": Ask which word in the options is the synonym of the target word, e.g.:
        "Which word in the options is the synonym of \\"<word>\\"?"
      - "options": 4 distinct single words of the same part of speech (1 true synonym + 3 plausible distractors).
      - "correct_answer": the exact synonym from "options" (must NOT equal "word").
      - "meaning": concise definition of the target word.
      - "explanation": 1-2 sentences explaining why the answer is synonymous and how the distractors differ.

   B) For "category": "error_spotting":
      - "word": short unique identifier of the grammar rule + error phrase (e.g., "compound-noun-plural: father-in-law").
      - "part_of_speech": grammar area, e.g. "Grammar • Nouns", "Grammar • Subject-Verb Agreement", "Grammar • Conditionals".
      - "prompt": Use this exact instruction format followed by a newline and the full sentence in quotes:
        "Parts of the following sentence have been given as options. Select the option that contains an error:\\n\\"<full sentence>\\""
      - "options": Split the sentence sequentially into EXACTLY 4 parts (without trailing slashes).
        * Exactly ONE part contains a clear, unambiguous grammatical error (e.g., "particularly both my father in laws,").
        * The other 3 parts MUST be 100% grammatically and orthographically correct (zero accidental typos!).
      - "correct_answer": the exact erroneous part from "options".
      - "meaning": the corrected version of the sentence (e.g., "Corrected: ...").
      - "explanation": 1-2 sentences explaining the exact grammar rule and why the other three segments are correct.

   C) For "category": "one_word":
      - "word": the correct single-word substitution (must match "correct_answer").
      - "part_of_speech": e.g. "noun", "adjective", "verb".
      - "prompt": Use this exact instruction format followed by a newline and the descriptive sentence in quotes:
        "In the following question, out of the four alternatives, the descriptive sentence is aptly described by just one word. Select the choice which gives the meaning the most appropriately:\\n\\"<descriptive sentence>\\""
      - "options": 4 distinct single-word options (craft clever, plausible distractors — e.g. sharing prefixes, roots, or domain, such as ["flora", "flock", "flotilla", "flounder"]).
      - "correct_answer": single word (no spaces) from "options".
      - "meaning": concise definition of the correct word.
      - "explanation": 1-2 sentences explaining why the word fits and briefly contrasting the distractors.

   D) For "category": "idiom":
      - "word": the idiom or phrase being tested (e.g., "burn the midnight oil").
      - "part_of_speech": "idiom".
      - "prompt": e.g., "Select the option that best expresses the meaning of the idiom: \\"<idiom>\\""
      - "options": 4 distinct options (1 accurate figurative meaning + 3 plausible or literal-trap distractors).
      - "correct_answer": the accurate meaning from "options".
      - "meaning": concise definition of the idiom.
      - "explanation": 1-2 sentences explaining the idiom's usage with a natural example sentence.

4. Common fields on EVERY question object:
   - "id": integer
   - "category": exact slot category
   - "word": string as defined above
   - "part_of_speech": string as defined above
   - "difficulty": exact slot difficulty ("Intermediate" | "Advanced" | "Expert")
   - "type": "mcq"
   - "prompt": string
   - "options": array of 4 distinct strings
   - "correct_answer": exact matching string from "options"
   - "accepted_answers": [correct_answer]
   - "meaning": string
   - "explanation": string
   (Do NOT include "tenses" for these categories.){retry_note}
""".strip()


class GeminiAPIError(RuntimeError):
    """Structured error from the Gemini REST API with optional HTTP status code."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def is_transient_error(exc: Exception) -> bool:
    """Return True for capacity, rate-limit, server, or network errors worth retrying."""
    if isinstance(exc, GeminiAPIError):
        return exc.status_code in (None, 408, 429, 500, 502, 503, 504)
    return isinstance(exc, (urllib.error.URLError, TimeoutError, OSError))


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
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="replace")
        raise GeminiAPIError(f"Gemini API HTTP {exc.code}: {err_text}", status_code=exc.code) from exc

    candidates = body.get("candidates") or []
    if not candidates:
        raise GeminiAPIError(f"Gemini API returned no candidates: {body}")
    parts = candidates[0].get("content", {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts).strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    return json.loads(text)


def discover_gemini_models(api_key: str) -> list[str]:
    """Query Gemini /v1beta/models to find available text generation models as fallbacks."""
    url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100"
    req = urllib.request.Request(url, headers={"x-goog-api-key": api_key}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"Could not list Gemini models for dynamic fallback: {exc}")
        return []

    discovered: list[str] = []
    for entry in body.get("models") or []:
        name = str(entry.get("name", "")).removeprefix("models/").strip()
        methods = entry.get("supportedGenerationMethods") or []
        lower = name.lower()
        if not lower.startswith("gemini-") or "generateContent" not in methods:
            continue
        if any(tok in lower for tok in EXCLUDED_MODEL_TOKENS):
            continue
        discovered.append(name)

    def _priority(model_name: str) -> tuple[int, str]:
        low = model_name.lower()
        if "flash-lite" in low:
            tier = 0
        elif "flash" in low:
            tier = 1
        elif "pro" in low:
            tier = 2
        else:
            tier = 3
        return (tier, low)

    return sorted(discovered, key=_priority)[:MAX_DISCOVERED_MODELS]


def absorb_valid_questions(
    candidate: dict,
    collected_by_slot: dict[int, dict],
    seen_items: set[str],
) -> tuple[list[str], list[str]]:
    """Keep every valid, non-repeated question that fits an unfilled blueprint slot."""
    questions = candidate.get("questions")
    if not isinstance(questions, list):
        raise ValueError("Response JSON 'questions' must be a list.")

    rejected_repeats: list[str] = []
    validation_errors: list[str] = []

    for idx, q in enumerate(questions, start=1):
        if isinstance(q, dict) and "category" not in q:
            q["category"] = "vocabulary"
        try:
            validate_question(q, idx)
        except ValueError as exc:
            validation_errors.append(str(exc))
            continue

        item_norm = str(q["word"]).strip().lower()
        if item_norm in seen_items:
            rejected_repeats.append(str(q["word"]).strip())
            continue

        cat = q.get("category", "vocabulary")
        matching_slot = next(
            (
                slot_idx
                for slot_idx, spec in enumerate(QUIZ_BLUEPRINT)
                if slot_idx not in collected_by_slot
                and spec == (cat, q["difficulty"], q["type"])
            ),
            None,
        )
        if matching_slot is None:
            validation_errors.append(
                f"Question {idx} ('{q['word']}') has ({cat}, {q['difficulty']}, {q['type']}) with no unfilled matching slot."
            )
            continue

        collected_by_slot[matching_slot] = q
        seen_items.add(item_norm)

    return rejected_repeats, validation_errors


def write_github_output(key: str, value: str) -> None:
    """Write a key=value pair to GITHUB_OUTPUT when running inside GitHub Actions."""
    output_file = os.environ.get("GITHUB_OUTPUT", "").strip()
    if output_file:
        with open(output_file, "a", encoding="utf-8") as fh:
            fh.write(f"{key}={value}\n")


def _chunk_specs(specs: list[dict[str, str | int]], size: int) -> list[list[dict[str, str | int]]]:
    """Split slot specifications into fixed-size chunks for concurrent Gemini requests."""
    return [specs[i : i + size] for i in range(0, len(specs), size)]


def _generate_batch_specs(
    quiz_date: str,
    slot_specs: list[dict[str, str | int]],
    is_vocab: bool,
    collected_by_slot: dict[int, dict],
    seen_items: set[str],
    banned_history: list[str],
    state_lock: threading.Lock,
    api_key: str,
    model_name: str,
    feedback: str | None,
) -> str | None:
    """Generate and absorb one concurrent batch of pre-assigned slot specifications."""
    with state_lock:
        banned_snapshot = list(banned_history)
        collected_now = len(collected_by_slot)

    prompt = (
        build_vocab_prompt(quiz_date, slot_specs, banned_snapshot, feedback=feedback)
        if is_vocab
        else build_practice_prompt(quiz_date, slot_specs, banned_snapshot, feedback=feedback)
    )
    label = "vocabulary" if is_vocab else "practice"
    print(
        f"Generating {len(slot_specs)} {label} slot(s) with '{model_name}' "
        f"(collected {collected_now}/{len(QUIZ_BLUEPRINT)})..."
    )
    candidate = call_gemini(prompt, api_key=api_key, model=model_name)

    with state_lock:
        repeats, errs = absorb_valid_questions(candidate, collected_by_slot, seen_items)
        banned_lower = {x.lower() for x in banned_history}
        for slot_idx in sorted(collected_by_slot):
            val = str(collected_by_slot[slot_idx]["word"]).strip()
            if val and val.lower() not in banned_lower:
                banned_history.append(val)
                banned_lower.add(val.lower())

    notes = []
    if repeats:
        notes.append(f"Rejected repeated items: {repeats}")
    if errs:
        notes.append(f"Validation issues: {errs}")
    return "; ".join(notes) if notes else None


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

    used = load_used_items()
    banned_history = used["words"][-400:] + used["idioms"][-100:] + used["errors"][-100:]
    seen_items = {w.lower() for group in used.values() for w in group}
    collected_by_slot: dict[int, dict] = {}
    state_lock = threading.Lock()
    active_models = [args.model] + [m for m in FALLBACK_MODELS if m != args.model]
    attempted_models: list[str] = list(active_models)
    discovered_extra = False

    vocab_feedback: str | None = None
    practice_feedback: str | None = None
    last_err: Exception | None = None
    total_slots = len(QUIZ_BLUEPRINT)
    deadline = time.monotonic() + MAX_GENERATION_SECONDS

    for round_idx in range(1, MAX_RETRY_ROUNDS + 1):
        model_idx = 0
        while model_idx < len(active_models):
            if time.monotonic() >= deadline:
                break
            model_name = active_models[model_idx]
            for attempt in range(1, 5):
                if time.monotonic() >= deadline:
                    break
                missing_all = [i for i in range(total_slots) if i not in collected_by_slot]
                if not missing_all:
                    break

                all_specs = build_slot_assignments(missing_all)
                vocab_specs = [s for s in all_specs if s["category"] == "vocabulary"]
                practice_specs = [s for s in all_specs if s["category"] != "vocabulary"]

                batches: list[tuple[bool, list[dict[str, str | int]], str | None]] = []
                for chunk in _chunk_specs(vocab_specs, VOCAB_BATCH_SIZE):
                    batches.append((True, chunk, vocab_feedback))
                for chunk in _chunk_specs(practice_specs, PRACTICE_BATCH_SIZE):
                    batches.append((False, chunk, practice_feedback))

                batch_errors: list[Exception] = []
                new_vocab_notes: list[str] = []
                new_practice_notes: list[str] = []

                with ThreadPoolExecutor(max_workers=len(batches)) as executor:
                    future_map = {
                        executor.submit(
                            _generate_batch_specs,
                            quiz_date,
                            chunk,
                            is_vocab,
                            collected_by_slot,
                            seen_items,
                            banned_history,
                            state_lock,
                            api_key,
                            model_name,
                            fb,
                        ): is_vocab
                        for is_vocab, chunk, fb in batches
                    }
                    for fut in as_completed(future_map):
                        is_vocab = future_map[fut]
                        try:
                            note = fut.result()
                            if note:
                                (new_vocab_notes if is_vocab else new_practice_notes).append(note)
                        except Exception as exc:
                            batch_errors.append(exc)

                if len(collected_by_slot) == total_slots:
                    break

                if new_vocab_notes:
                    vocab_feedback = "; ".join(new_vocab_notes)
                if new_practice_notes:
                    practice_feedback = "; ".join(new_practice_notes)

                fatal_exc = next(
                    (
                        e for e in batch_errors
                        if not isinstance(e, (ValueError, json.JSONDecodeError))
                        and not is_transient_error(e)
                        and not (isinstance(e, GeminiAPIError) and e.status_code in (400, 404))
                    ),
                    None,
                )
                if fatal_exc is not None:
                    raise fatal_exc

                unavail_exc = next(
                    (e for e in batch_errors if isinstance(e, GeminiAPIError) and e.status_code in (400, 404)),
                    None,
                )
                if unavail_exc is not None:
                    last_err = unavail_exc
                    print(f"Model '{model_name}' unsupported or unavailable (HTTP {unavail_exc.status_code}); skipping it.")
                    active_models.pop(model_idx)
                    model_idx -= 1
                    break

                transient_exc = next((e for e in batch_errors if is_transient_error(e)), None)
                if transient_exc is not None:
                    last_err = transient_exc
                    print(f"Model '{model_name}' round {round_idx} attempt {attempt} transient error: {transient_exc}")
                    break

                json_exc = next((e for e in batch_errors if isinstance(e, (ValueError, json.JSONDecodeError))), None)
                if json_exc is not None:
                    last_err = json_exc
                    msg = f"Previous JSON output was invalid: {json_exc}"
                    vocab_feedback = msg
                    practice_feedback = msg
                    print(msg)
                else:
                    print(
                        f"Progress {len(collected_by_slot)}/{total_slots} after round {round_idx} attempt {attempt}. "
                        f"Vocab note: {vocab_feedback or 'ok'}; Practice note: {practice_feedback or 'ok'}"
                    )

            if len(collected_by_slot) == total_slots:
                break
            model_idx += 1

        if len(collected_by_slot) == total_slots or time.monotonic() >= deadline:
            break

        if not discovered_extra:
            discovered_extra = True
            for extra_model in discover_gemini_models(api_key):
                if extra_model not in attempted_models:
                    active_models.append(extra_model)
                    attempted_models.append(extra_model)

        if not active_models:
            break

        if round_idx < MAX_RETRY_ROUNDS:
            base_wait = ROUND_BACKOFF_SECONDS[min(round_idx - 1, len(ROUND_BACKOFF_SECONDS) - 1)]
            remaining = max(0.0, deadline - time.monotonic())
            wait_sec = min(base_wait + random.uniform(0, 4), remaining)
            if wait_sec <= 0:
                break
            print(
                f"Round {round_idx}/{MAX_RETRY_ROUNDS} finished with {len(collected_by_slot)}/{total_slots} questions. "
                f"Waiting {wait_sec:.1f}s before retrying across {active_models}..."
            )
            time.sleep(wait_sec)

    if len(collected_by_slot) != total_slots:
        raise RuntimeError(
            f"Only collected {len(collected_by_slot)}/{total_slots} valid questions across {attempted_models}: "
            f"{last_err or practice_feedback or vocab_feedback}"
        )

    ordered_questions = []
    for slot_idx in range(total_slots):
        q = dict(collected_by_slot[slot_idx])
        q["id"] = slot_idx + 1
        ordered_questions.append(q)

    quiz_data = {
        "date": quiz_date,
        "title": f"Daily {total_slots}-Question English Challenge — {quiz_date}",
        "questions": ordered_questions,
    }
    validate_quiz_data(quiz_data)

    QUIZZES_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(quiz_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_github_output("skipped", "false")
    print(f"Generated valid quiz JSON: {out_path}")


if __name__ == "__main__":
    main()
