# Quizller — Daily 30-Question English Quiz Agent

Generates a daily 30-question English **MCQ** quiz across Intermediate to Difficult levels (`Intermediate`, `Advanced`, `Expert`) covering **Vocabulary (10)**, **Synonyms (5)**, **Error Spotting (5)**, **One-Word Substitution (5)**, and **Idioms & Phrases (5)**, renders a standalone interactive HTML quiz page (with a full section/difficulty scorecard and **all 12 English tenses** in example sentences for every vocabulary word), and emails the live quiz link via Gmail SMTP.

## Files
- `.github/workflows/daily-quiz.yml`: GitHub Actions workflow that runs daily in the cloud (configured via `schedule_config.json`, currently **5:30 PM IST** target with 4 staggered off-peak crons: **5:23 PM, 5:33 PM, 5:48 PM, 6:08 PM IST**) and supports manual/API runs via `workflow_dispatch`.
- `cloud_trigger/google_apps_script.gs`: Free, zero-limit Google Apps Script cloud trigger that reliably fires `workflow_dispatch` every day even when your PC is off (bypasses GitHub's best-effort cron delays/drops).
- `generate_quiz.py`: Calls the Gemini API (`GEMINI_API_KEY`) to generate 30 fresh questions (10 vocabulary + 5 synonyms + 5 error spotting + 5 one-word substitution + 5 idioms) not in `used_words.json` and writes `quizzes/YYYY-MM-DD.json`.
- `build_and_send_quiz.py`: Validates quiz JSON, renders `quizzes/quiz_YYYY-MM-DD.html`, updates `used_words.json`, and emails the HTML file to `developer.prashant172@gmail.com` from `quizller.agent@gmail.com` (reads secrets from env vars in CI or `smtp_config.json` locally).
- `schedule_config.json`: Stores the configurable daily schedule time (`hour`, `minute`, `timezone`).
- `update_schedule.py`: Updates `schedule_config.json` and converts the local time to UTC in `.github/workflows/daily-quiz.yml`.
- `smtp_config.json`: Local-only SMTP configuration (ignored by `.gitignore` — never commit this file).
- `used_words.json`: Tracks previously tested words so daily quizzes never repeat words.
- `quizzes/`: Stores daily quiz JSON inputs (`YYYY-MM-DD.json`) and rendered HTML quizzes (`quiz_YYYY-MM-DD.html`).

## GitHub Actions & GitHub Pages Setup
1. Initialize git (if not already initialized) and push this repository to GitHub (make the repo **Public** if on a free GitHub plan so GitHub Pages can host the quiz links; `smtp_config.json` is excluded by `.gitignore`).
2. Enable GitHub Pages in **Settings → Pages → Build and deployment → Source** and select **GitHub Actions**.
3. In your GitHub repository, go to **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `GEMINI_API_KEY`: Your Google AI Studio / Gemini API key.
   - `SMTP_EMAIL`: `quizller.agent@gmail.com`
   - `SMTP_PASSWORD`: Your 16-character Gmail App Password.
   - `RECIPIENT_EMAIL`: `developer.prashant172@gmail.com`
   *(Optional: under the **Variables** tab, you can set `GEMINI_MODEL` to override the default `gemini-3.5-flash-lite`.)*
4. Go to **Actions → Daily Quizller 10-Word Test → Run workflow** to publish your first quiz link and receive the email immediately!

## Bulletproof Free Cloud Trigger (Recommended)
GitHub Actions `on: schedule` runs on a best-effort shared queue and can be delayed or dropped even at off-peak times. To guarantee exact-window daily delivery for **$0 with no limits** (even when your PC is off), use `cloud_trigger/google_apps_script.gs`:
1. Create a fine-grained GitHub PAT for `Sampurna1524/Quizller` with **Actions: Read and write** and **Contents: Read-only**.
2. Open [script.google.com](https://script.google.com), create a new project, and paste `cloud_trigger/google_apps_script.gs`.
3. In **Project Settings → Script properties**, add `GITHUB_PAT` with your token.
4. Run `setupTrigger` once from the editor toolbar to install the 15-minute cloud check (uses ~5 fetches/day out of Google's 20,000/day free quota).

## Changing the Daily Schedule Time
Run `update_schedule.py` with any 12-hour or 24-hour time (and optional `--timezone`), then commit and push `.github/workflows/daily-quiz.yml` and `schedule_config.json`:
```powershell
python update_schedule.py --time "9:00 PM"
python update_schedule.py --time "8:30 PM" --timezone "Asia/Kolkata"
```

## Quiz JSON Schema (`quizzes/YYYY-MM-DD.json`)
- Top-level keys: `date` (`YYYY-MM-DD`), `title`, `questions` (30 items for daily multi-category tests; 10 items for legacy vocabulary-only quizzes).
- Each question requires:
  - `id` (`1`–`30`)
  - `category`: one of `"vocabulary"` (10), `"synonym"` (5), `"error_spotting"` (5), `"one_word"` (5), `"idiom"` (5) (defaults to `"vocabulary"` for legacy 10-word quizzes)
  - `word` (unique target word, idiom, or grammar-error key not in `used_words.json`)
  - `part_of_speech` (`noun`, `verb`, `adjective`, `adverb`, `"idiom"`, or `"Grammar • ..."` for error spotting)
  - `difficulty`: one of `"Intermediate"`, `"Advanced"`, `"Expert"` (all 3 must appear; `"Beginner"` is also supported for older quizzes)
  - `type`: `"mcq"` (30 MCQ questions; `"fill_blank"` remains supported for older archived quizzes)
  - `prompt`: MCQ question text
  - `options`: 4 options (required for `"mcq"`)
  - `correct_answer`: exact option string from `options`
  - `accepted_answers`: optional array of accepted strings for `"fill_blank"`
  - `meaning`: concise definition (or corrected sentence for `"error_spotting"`)
  - `explanation`: short usage/answer explanation
  - `tenses`: required for `"vocabulary"` (all 12 keys):
    `Simple Present`, `Present Continuous`, `Present Perfect`, `Present Perfect Continuous`,
    `Simple Past`, `Past Continuous`, `Past Perfect`, `Past Perfect Continuous`,
    `Simple Future`, `Future Continuous`, `Future Perfect`, `Future Perfect Continuous`
