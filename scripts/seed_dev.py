"""Fill the local dev database with sample members, chores and calendars.

    .venv/bin/python scripts/seed_dev.py            # into ./dev-data (refuses if not empty)
    .venv/bin/python scripts/seed_dev.py --reset    # wipe ./dev-data/app.db first
    .venv/bin/python scripts/seed_dev.py --history  # also add 90 days of chore history (or --history 30)
    PORT=8000 .venv/bin/python scripts/seed_dev.py  # if the dev server runs on another port

The calendars point at the dev server's generated feeds (/dev/sample/<name>.ics), so
start ./scripts/dev.sh afterwards (or press Refresh all) to load them.

--history also works on a database that already has members: it only adds history for past
days, for the chores that exist now, and never changes rows that are already there.
"""

import argparse
import os
import random
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_DATA = ROOT / "dev-data"

COMPLETION_RATES = [0.95, 0.85, 0.7, 0.5]   # by member order, so people's percentages differ


def seed_history(days, today):
    """Add done and missed chores for the `days` days before today. Returns (done, missed) added."""
    from app import models
    from app.db import get_db

    rates = {m["id"]: COMPLETION_RATES[i % len(COMPLETION_RATES)]
             for i, m in enumerate(models.list_members())}
    start, yesterday = today - timedelta(days=days), today - timedelta(days=1)
    done = missed = 0
    db = get_db()
    with db:
        for i in range(days):
            day = start + timedelta(days=i)
            for bar in models.chores_for_day(day):
                for m in bar["members"]:
                    # Seeded per chore and day, so running this again gives the same history.
                    rng = random.Random(f"{day}/{bar['id']}/{m['id']}")
                    completed_at = None
                    if rng.random() < rates[m["id"]]:
                        at = time(rng.randint(7, 20), rng.randint(0, 59), rng.randint(0, 59))
                        completed_at = datetime.combine(day, at).isoformat()
                    added = db.execute(
                        "INSERT OR IGNORE INTO chore_history"
                        " (date, chore_id, member_id, chore_name, member_name, completed_at)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (day.isoformat(), bar["id"], m["id"], bar["chore"], m["name"], completed_at),
                    ).rowcount
                    if completed_at:
                        done += added
                    else:
                        missed += added
        db.execute("UPDATE settings SET value = MIN(value, ?) WHERE key = 'chore_history_start'",
                   (start.isoformat(),))
        db.execute("UPDATE settings SET value = MAX(value, ?) WHERE key = 'chore_history_through'",
                   (yesterday.isoformat(),))
    return done, missed


def print_history(days):
    done, missed = seed_history(days, date.today())
    print(f"Added {days} days of chore history: {done} done, {missed} missed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete the dev database first")
    parser.add_argument("--history", nargs="?", type=int, const=90, metavar="DAYS",
                        help="add chore history for the past DAYS days (default 90)")
    args = parser.parse_args()
    if args.history is not None and args.history < 1:
        parser.error("--history needs at least 1 day")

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
            if args.history:
                print_history(args.history)
                return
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
        if args.history:
            print_history(args.history)

    print(f"Seeded {data_dir}: 4 members, 7 chores, 2 calendars.")
    print(f"Run ./scripts/dev.sh and open http://localhost:{port}/display")


if __name__ == "__main__":
    main()
