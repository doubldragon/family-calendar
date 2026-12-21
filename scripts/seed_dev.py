"""Fill the local dev database with sample members, chores and calendars.

    .venv/bin/python scripts/seed_dev.py            # into ./dev-data (refuses if not empty)
    .venv/bin/python scripts/seed_dev.py --reset    # wipe ./dev-data/app.db first
    PORT=8000 .venv/bin/python scripts/seed_dev.py  # if the dev server runs on another port

The calendars point at the dev server's generated feeds (/dev/sample/<name>.ics), so
start ./scripts/dev.sh afterwards (or press Refresh all) to load them.
"""

import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_DATA = ROOT / "dev-data"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete the dev database first")
    args = parser.parse_args()

    data_dir = Path(os.environ.setdefault("FAMCAL_DATA_DIR", str(DEFAULT_DATA))).resolve()
    if data_dir == (Path.home() / "family-calendar-data").resolve():
        sys.exit("Refusing to seed the real data folder (~/family-calendar-data). Use a dev folder.")
    os.environ["FAMCAL_NO_SCHEDULER"] = "1"
    port = os.environ.get("PORT", "5050")

    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            (data_dir / f"app.db{suffix}").unlink(missing_ok=True)

    from app import create_app, ics, models
    from app.db import get_db
    from app.dev_sample import sample_ics

    app = create_app()
    with app.app_context():
        if models.list_members():
            sys.exit(f"{data_dir} already has members. Use --reset to start over.")

        ids = {name: models.create_member(name, color) for name, color in [
            ("Alex", "#e6194b"), ("Blair", "#3cb44b"), ("Casey", "#4363d8"), ("Drew", "#f58231")]}
        a, b, c, d = ids["Alex"], ids["Blair"], ids["Casey"], ids["Drew"]
        today = date.today()

        models.create_rotating_chore("Dishes", [a, b, c, d], list(range(7)), a, today)
        models.create_rotating_chore("Feed the dog", [c, d], list(range(7)), d, today)
        models.create_rotating_chore("Take out trash", [a, b], [0, 3], b, today)        # Mon, Thu
        models.create_rotating_chore("Vacuum living room", [b, c, d], [5], c, today)    # Sat
        models.create_rotating_chore("Laundry", [a, d], [2, 6], a, today)               # Wed, Sun
        models.create_dated_chores("Clean your room", [a, b, c, d], [today, today + timedelta(days=7)])
        models.create_dated_chores("Rake leaves", [b, d], [today + timedelta(days=2)])

        models.set_shared_color("#911eb4")
        base = f"http://localhost:{port}/dev/sample"
        cals = [
            models.create_calendar("Alex activities", f"{base}/alex.ics", a),
            models.create_calendar("Family", f"{base}/family.ics", None),
        ]
        # Load events now (same parser as a real refresh) so the display isn't empty on first run.
        start, end = ics.fetch_window(today)
        for cal_id, name in zip(cals, ["alex", "family"]):
            events = ics.parse_events(sample_ics(name, today).encode(), start, end)
            ics.store_events(get_db(), cal_id, events)

    print(f"Seeded {data_dir}: 4 members, 7 chores, 2 calendars.")
    print(f"Run ./scripts/dev.sh and open http://localhost:{port}/display")


if __name__ == "__main__":
    main()
