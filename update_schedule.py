"""Update the configurable daily schedule time for Quizller across config, GitHub Actions, and local automation."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
SCHEDULE_CONFIG_PATH = BASE_DIR / "schedule_config.json"
WORKFLOW_PATH = BASE_DIR / ".github" / "workflows" / "daily-quiz.yml"
SIDECAR_PATH = Path.home() / ".gemini" / "config" / "sidecars" / "daily-quizller-vocab-test" / "sidecar.json"


def format_12h(hour: int, minute: int) -> str:
    """Format 24-hour time into human-readable 12-hour format (e.g., 9:00 PM)."""
    dt = datetime(2026, 1, 1, hour, minute)
    return dt.strftime("%I:%M %p").lstrip("0")


def parse_time_str(time_str: str) -> tuple[int, int]:
    """Parse HH:MM (24-hour) or H:MM AM/PM into (hour, minute)."""
    cleaned = time_str.strip().upper()
    m24 = re.fullmatch(r"(\d{1,2}):(\d{2})", cleaned)
    if m24:
        hour, minute = int(m24.group(1)), int(m24.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Invalid 24-hour time: {time_str}")
        return hour, minute

    m12 = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(AM|PM)", cleaned)
    if m12:
        hour = int(m12.group(1))
        minute = int(m12.group(2) or "0")
        meridiem = m12.group(3)
        if not (1 <= hour <= 12 and 0 <= minute <= 59):
            raise ValueError(f"Invalid 12-hour time: {time_str}")
        if meridiem == "AM":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
        return hour, minute

    raise ValueError(f"Could not parse time '{time_str}'. Use '21:00' or '9:00 PM'.")


def to_utc_cron(hour: int, minute: int, timezone: str) -> tuple[str, str]:
    """Convert local (hour, minute, timezone) into a UTC 5-field cron expression and HH:MM label."""
    local_now = datetime.now(ZoneInfo(timezone))
    local_dt = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    utc_dt = local_dt.astimezone(ZoneInfo("UTC"))
    return f"{utc_dt.minute} {utc_dt.hour} * * *", utc_dt.strftime("%H:%M")


def sync_schedule(hour: int, minute: int, timezone: str) -> None:
    """Save schedule_config.json and update GitHub Actions workflow + local sidecar if accessible."""
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid hour/minute: {hour}:{minute}")

    cfg = {"hour": hour, "minute": minute, "timezone": timezone}
    SCHEDULE_CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    human_time = format_12h(hour, minute)
    utc_cron, utc_hhmm = to_utc_cron(hour, minute, timezone)

    if WORKFLOW_PATH.exists():
        wf_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        new_line = f'    - cron: "{utc_cron}" # {human_time} {timezone} ({utc_hhmm} UTC)'
        updated_text, count = re.subn(
            r'^\s*-\s*cron:.*$',
            new_line,
            wf_text,
            count=1,
            flags=re.MULTILINE,
        )
        if count == 0:
            raise ValueError(f"Could not find cron line in {WORKFLOW_PATH}")
        WORKFLOW_PATH.write_text(updated_text, encoding="utf-8")
        print(f"Updated GitHub Actions cron: {utc_cron} ({human_time} {timezone} / {utc_hhmm} UTC)")

    cron_expr = f"CRON_TZ={timezone} {minute} {hour} * * *"
    if SIDECAR_PATH.exists():
        try:
            sidecar = json.loads(SIDECAR_PATH.read_text(encoding="utf-8"))
            if isinstance(sidecar.get("args"), list) and sidecar["args"]:
                sidecar["args"][0] = cron_expr
            sidecar["description"] = (
                f"Every day at {human_time} ({timezone}), generates a 10-word English vocabulary test "
                "across all difficulty levels (MCQs + Fill in the Blanks) with a full answer scorecard "
                "and all-12-tenses example sentences, renders the interactive HTML quiz, and emails it "
                "to developer.prashant172@gmail.com."
            )
            SIDECAR_PATH.write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")
            print(f"Updated local automation schedule: {cron_expr}")
        except PermissionError:
            print("Skipped updating local automation config (outside workspace permissions).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure the daily Quizller schedule time.")
    parser.add_argument(
        "--time",
        help="Daily run time, e.g. '21:00' or '9:00 PM'. If omitted, syncs from schedule_config.json.",
    )
    parser.add_argument("--timezone", help="IANA timezone name (defaults to value in schedule_config.json).")
    args = parser.parse_args()

    if SCHEDULE_CONFIG_PATH.exists():
        current = json.loads(SCHEDULE_CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        current = {"hour": 21, "minute": 0, "timezone": "Asia/Kolkata"}

    timezone = args.timezone or current.get("timezone", "Asia/Kolkata")
    if args.time:
        hour, minute = parse_time_str(args.time)
    else:
        hour = int(current.get("hour", 21))
        minute = int(current.get("minute", 0))

    sync_schedule(hour, minute, timezone)


if __name__ == "__main__":
    main()
