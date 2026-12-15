"""Sample ICS feeds for local development (served at /dev/sample/<name>.ics in dev mode).

Events are placed relative to the current month so the sample never goes stale, and
deliberately include the tricky layout cases: overlapping multi-day bars, bars that
cross a week boundary, an overnight event, and a crowded day that overflows.
"""

from datetime import date, datetime, timedelta


def _first_weekday_on_or_after(day: date, weekday: int) -> date:
    return day + timedelta(days=(weekday - day.weekday()) % 7)


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y%m%dT%H%M%S")


def _event(uid, summary, start, end, all_day=False, rrule=None):
    lines = ["BEGIN:VEVENT", f"UID:{uid}@dev", f"SUMMARY:{summary}"]
    if all_day:
        lines += [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}"]
    else:
        lines += [f"DTSTART:{_stamp(start)}", f"DTEND:{_stamp(end)}"]  # floating = local time
    if rrule:
        lines.append(f"RRULE:{rrule}")
    lines.append("END:VEVENT")
    return lines


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute)


def sample_ics(name: str, today: date) -> str:
    first = today.replace(day=1)
    # Sunday-start month grid begins on or before the 1st.
    week2_sun = _first_weekday_on_or_after(first + timedelta(days=1), 6)  # 2nd Sunday-ish
    events: list[list[str]] = []

    if name == "alex":
        mon = _first_weekday_on_or_after(first - timedelta(days=7), 0)
        sat = _first_weekday_on_or_after(first, 5)
        events.append(_event("piano", "Piano lesson", _at(mon, 16), _at(mon, 16, 30),
                             rrule="FREQ=WEEKLY;BYDAY=MO;COUNT=12"))
        events.append(_event("soccer", "Soccer practice", _at(sat, 9), _at(sat, 10, 30),
                             rrule="FREQ=WEEKLY;BYDAY=SA;COUNT=8"))
        busy = today + timedelta(days=2)
        for i, (h, title) in enumerate([(8, "Dentist"), (10, "Field trip"), (12, "Lunch w/ Sam"),
                                        (15, "Tutoring"), (17, "Scouts"), (19, "Band concert")]):
            events.append(_event(f"busy{i}", title, _at(busy, h), _at(busy, h + 1)))
        camp_start = week2_sun - timedelta(days=2)  # Fri -> Mon, crosses the week boundary
        events.append(_event("camp", "Robotics camp", camp_start, camp_start + timedelta(days=4), all_day=True))
        fri = _first_weekday_on_or_after(first + timedelta(days=17), 4)
        events.append(_event("conf", "Debate tournament", _at(fri, 17), _at(fri + timedelta(days=2), 14)))
    elif name == "family":
        vac = _first_weekday_on_or_after(first + timedelta(days=18), 3)  # Thu, 9 days
        events.append(_event("vacation", "Beach vacation", vac, vac + timedelta(days=9), all_day=True))
        events.append(_event("grandma", "Grandma visiting", vac + timedelta(days=2),
                             vac + timedelta(days=5), all_day=True))
        events.append(_event("noschool", "No school", today + timedelta(days=4),
                             today + timedelta(days=5), all_day=True))
        fri = _first_weekday_on_or_after(first, 4)
        events.append(_event("movie", "Movie night", _at(fri, 19), _at(fri, 21),
                             rrule="FREQ=WEEKLY;BYDAY=FR;COUNT=6"))
        late = today + timedelta(days=1)
        events.append(_event("late", "Late dinner", _at(late, 22), _at(late + timedelta(days=1), 1)))
        events.append(_event("today", "Pick up groceries", _at(today, 17, 30), _at(today, 18)))

    body = [line for ev in events for line in ev]
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//family-calendar//dev sample//EN",
                        *body, "END:VCALENDAR", ""])
