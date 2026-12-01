"""Update the configurable daily schedule time for Quizller across config, GitHub Actions, and local automation."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
SCHEDULE_CONFIG_PATH = BASE_DIR / "schedule_config.json"
WORKFLOW_PATH = BASE_DIR / ".github" / "workflows" / "daily-quiz.yml"
SIDECAR_PATH = Path.home() / ".gemini" / "config" / "sidecars" / "daily-quizller-vocab-test" / "sidecar.json"


def format_12h(dt: datetime) -> str:
    """Format a datetime's time into human-readable 12-hour format (e.g., 5:00 PM)."""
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

    raise ValueError(f"Could not parse time '{time_str}'. Use '17:00' or '5:00 PM'.")


def avoid_peak_minute(dt_utc: datetime) -> datetime:
    """Nudge away from :00, :15, :30, and :45 UTC where GitHub Actions cron queues frequently drop runs."""
    if dt_utc.minute in (0, 15, 30, 45):
        return dt_utc - timedelta(minutes=1)
    return dt_utc


def build_offpeak_crons(hour: int, minute: int, timezone: str) -> list[tuple[str, str, str]]:
    """Build primary (-7m) and staggered catch-up (+3m, +18m, +38m) off-peak UTC crons."""
    local_now = datetime.now(ZoneInfo(timezone))
    target_local = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)

    offsets = (
        ("primary off-peak", -7),
        ("catch-up 1", 3),
        ("catch-up 2", 18),
        ("catch-up 3", 38),
    )
    results = []
    for label, offset in offsets:
        dt_local = target_local + timedelta(minutes=offset)
        dt_utc = avoid_peak_minute(dt_local.astimezone(ZoneInfo("UTC")))
        dt_local_adj = dt_utc.astimezone(ZoneInfo(timezone))
        cron = f"{dt_utc.minute} {dt_utc.hour} * * *"
        comment = f"{format_12h(dt_local_adj)} {timezone} ({dt_utc.strftime('%H:%M')} UTC, {label})"
        results.append((cron, comment, dt_utc.strftime("%H:%M")))
    return results


def sync_schedule(hour: int, minute: int, timezone: str) -> None:
    """Save schedule_config.json and update GitHub Actions workflow + local sidecar if accessible."""
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid hour/minute: {hour}:{minute}")

    cfg = {"hour": hour, "minute": minute, "timezone": timezone}
    SCHEDULE_CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    target_dt = datetime(2026, 1, 1, hour, minute)
    human_time = format_12h(target_dt)
    crons = build_offpeak_crons(hour, minute, timezone)

    if WORKFLOW_PATH.exists():
        wf_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        cron_lines = "\n".join(f'    # {comment}\n    - cron: "{cron}"' for cron, comment, _ in crons)
        replacement_block = f"    # BEGIN_SCHEDULE\n{cron_lines}\n    # END_SCHEDULE"
        updated_text, count = re.subn(
            r"^\s*# BEGIN_SCHEDULE.*?# END_SCHEDULE",
            replacement_block,
            wf_text,
            count=1,
            flags=re.MULTILINE | re.DOTALL,
        )
        if count == 0:
            raise ValueError(f"Could not find # BEGIN_SCHEDULE / # END_SCHEDULE block in {WORKFLOW_PATH}")
        WORKFLOW_PATH.write_text(updated_text, encoding="utf-8")
        print(f"Updated GitHub Actions crons for {human_time} {timezone}: {[c[0] for c in crons]}")

    cron_expr = f"CRON_TZ={timezone} {minute} {hour} * * *"
    if SIDECAR_PATH.exists():
        try:
            sidecar = json.loads(SIDECAR_PATH.read_text(encoding="utf-8"))
            if isinstance(sidecar.get("args"), list) and sidecar["args"]:
                sidecar["args"][0] = cron_expr
            sidecar["description"] = (
                f"Every day at {human_time} ({timezone}), generates a 10-word English vocabulary MCQ test "
                "across Intermediate to Difficult levels with a full answer scorecard "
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
        help="Daily run time, e.g. '17:00' or '5:00 PM'. If omitted, syncs from schedule_config.json.",
    )
    parser.add_argument("--timezone", help="IANA timezone name (defaults to value in schedule_config.json).")
    args = parser.parse_args()

    if SCHEDULE_CONFIG_PATH.exists():
        current = json.loads(SCHEDULE_CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        current = {"hour": 17, "minute": 0, "timezone": "Asia/Kolkata"}

    timezone = args.timezone or current.get("timezone", "Asia/Kolkata")
    if args.time:
        hour, minute = parse_time_str(args.time)
    else:
        hour = int(current.get("hour", 17))
        minute = int(current.get("minute", 0))

    sync_schedule(hour, minute, timezone)


if __name__ == "__main__":
    main()
