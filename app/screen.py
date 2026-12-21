"""Monitor schedule: should the screen be on right now?

deploy/screen.sh runs `python -m app.screen` every minute and switches the monitor
when the answer changes. Times come from screen_off / screen_on in settings.toml.
Vacations (admin Calendars page) also keep it off: from noon on a vacation's first day
until noon on its last day. The display uses the same rule to pause the photo slideshow.
"""

import sqlite3
import sys
from datetime import date, datetime, time

VACATION_SWITCH = time(12, 0)   # off at noon on the first day, back on at noon on the last


def parse_hhmm(text: str) -> time:
    hours, minutes = str(text).strip().split(":")
    return time(int(hours), int(minutes))


def screen_should_be_on(now: time, off: str, on: str) -> bool:
    """Nightly rule: True if `now` is outside the off period [off, on). Handles periods that
    cross midnight (23:00 -> 06:30) and ones that don't (01:00 -> 05:00). Equal times = never off."""
    off_t, on_t = parse_hhmm(off), parse_hhmm(on)
    if off_t == on_t:
        return True
    if off_t < on_t:
        return not (off_t <= now < on_t)
    return on_t <= now < off_t


def on_vacation(now: datetime, vacations) -> bool:
    """True between noon on a vacation's first day and noon on its last day.
    `vacations`: (first day, last day) date pairs."""
    first_half = now.time() < VACATION_SWITCH
    today = now.date()
    for start, end in vacations:
        if start <= today <= end and not (today == start and first_half) \
                and not (today == end and not first_half):
            return True
    return False


def screen_on_at(now: datetime, off: str, on: str, vacations=()) -> bool:
    """The full rule: not on vacation, and outside the nightly off period."""
    return not on_vacation(now, vacations) and screen_should_be_on(now.time(), off, on)


def read_vacations(conn) -> list[tuple[date, date]]:
    return [(date.fromisoformat(s), date.fromisoformat(e))
            for s, e in conn.execute("SELECT start_date, end_date FROM vacations")]


def _vacations_from_db(path) -> list:
    """Vacations, or none if the database can't be read (not created or migrated yet, busy)."""
    if not path.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            return read_vacations(conn)
        finally:
            conn.close()
    except (sqlite3.Error, ValueError) as exc:
        print(f"Couldn't read vacations ({exc}); using the nightly schedule only", file=sys.stderr)
        return []


def main() -> int:
    from .config import data_dir, load_settings
    directory = data_dir()
    settings = load_settings(directory)
    vacations = _vacations_from_db(directory / "app.db")
    try:
        on = screen_on_at(datetime.now(), settings["screen_off"], settings["screen_on"], vacations)
    except (ValueError, TypeError):
        print("off" if on_vacation(datetime.now(), vacations) else "on")   # bad setting: stay on
        print("settings.toml: screen_off / screen_on must look like \"23:00\"", file=sys.stderr)
        return 0
    print("on" if on else "off")
    return 0


if __name__ == "__main__":
    sys.exit(main())
