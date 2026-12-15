"""Single source of "now" for the app.

In dev mode the display routes may set g.fake_now from ?date= / ?time= so the
display, the chore rotation and the API all agree on the pretend date and time.
"""

from datetime import date, datetime

from flask import g, has_request_context


def now() -> datetime:
    if has_request_context() and g.get("fake_now") is not None:
        return g.fake_now
    return datetime.now().replace(microsecond=0)


def today() -> date:
    return now().date()


def parse_override(date_arg: str | None, time_arg: str | None) -> datetime | None:
    """Build a pretend 'now' from ?date=YYYY-MM-DD and/or ?time=HH:MM. None if neither is valid."""
    real = datetime.now().replace(microsecond=0)
    day, clock_time = None, None
    if date_arg:
        try:
            day = date.fromisoformat(date_arg)
        except ValueError:
            pass
    if time_arg:
        try:
            clock_time = datetime.strptime(time_arg, "%H:%M").time()
        except ValueError:
            pass
    if day is None and clock_time is None:
        return None
    return datetime.combine(day or real.date(), clock_time or real.time())
