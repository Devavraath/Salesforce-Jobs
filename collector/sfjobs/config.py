"""Paths, environment and run-wide settings."""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("SFJOBS_DB", DATA_DIR / "jobs.db"))
TRACKER_PATH = Path(os.environ.get("SFJOBS_TRACKER", ROOT / "tracker" / "salesforce_jobs_tracker.xlsx"))
LOG_DIR = ROOT / "logs"


IST = ZoneInfo("Asia/Kolkata")

# A posting is "gone" once it has been missing from this many consecutive
# successful runs of its source (decision confirmed with the user).
GONE_AFTER_MISSED_RUNS = 2
# Cross-source duplicates must have been posted within this many days of each other.
DEDUPE_WINDOW_DAYS = 30

# Identify honestly as a script. Sites that block it are skipped, never evaded.
USER_AGENT = "sfjobs-dashboard/1.0 (personal job-market tracker; 1 run/day)"
REQUEST_DELAY_SECONDS = 1.0
REQUEST_TIMEOUT_SECONDS = 30


def load_env() -> None:
    """Load KEY=VALUE lines from ROOT/.env into os.environ (no override)."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
