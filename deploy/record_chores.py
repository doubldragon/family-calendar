"""Save yesterday's missed chores to the chore history. Run nightly by update.sh.

    ~/family-calendar/.venv/bin/python ~/family-calendar/deploy/record_chores.py

Safe to run at any time: each day is recorded once, after it's over.
"""

import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["FAMCAL_NO_SCHEDULER"] = "1"   # the running app already refreshes calendars etc.

from app import create_app, models  # noqa: E402

with create_app().app_context():
    print(f"Missed chores recorded: {models.record_chore_history(date.today())}")
