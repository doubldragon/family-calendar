"""Chore scheduling rules. Pure functions: no database, no Flask.

Rotating (cyclical) chores
    Scheduled on a set of weekdays (Monday = 0). Each scheduled day goes to the next
    person in the rotation order. Whose turn it is on a given day:

        index = (rotation_offset + occurrences(start_date, day)) % len(assignees)

    where occurrences() counts scheduled days in [start_date, day). So on the first
    scheduled day on or after start_date, the person at `rotation_offset` is up.
    Edits "re-anchor": start_date becomes today and rotation_offset points at whoever
    should be next, so changing the list or weekdays never makes the rotation jump.

Specific-date chores
    One date each. Every assignee does it on that date.

Vacations
    The functions below take an optional `skip`: a set of vacation dates. A skipped day
    isn't scheduled and doesn't count as a turn, so the rotation picks up after a vacation
    with whoever was next before it.
"""

from datetime import date, timedelta

WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def parse_weekdays(csv: str | None) -> list[int]:
    if not csv:
        return []
    return sorted({int(x) for x in csv.split(",") if x.strip().isdigit() and 0 <= int(x) <= 6})


def format_weekdays_csv(weekdays) -> str:
    return ",".join(str(d) for d in sorted(set(weekdays)))


def describe_weekdays(weekdays: list[int]) -> str:
    if len(weekdays) == 7:
        return "Every day"
    if weekdays == [0, 1, 2, 3, 4]:
        return "Weekdays"
    if weekdays == [5, 6]:
        return "Weekends"
    return ", ".join(WEEKDAY_NAMES[d] for d in weekdays)


def count_occurrences(start: date, end: date, weekdays: list[int], skip=frozenset()) -> int:
    """Number of days d with start <= d < end whose weekday is in `weekdays`, not in `skip`.

    Negative if end is before start (needed when looking at past dates).
    """
    if end < start:
        return -count_occurrences(end, start, weekdays, skip)
    days = (end - start).days
    full_weeks, remainder = divmod(days, 7)
    wanted = set(weekdays)
    count = full_weeks * len(wanted)
    first = start.weekday()
    count += sum(1 for i in range(remainder) if (first + i) % 7 in wanted)
    return count - sum(1 for d in skip if start <= d < end and d.weekday() in wanted)


def is_scheduled(day: date, weekdays: list[int], skip=frozenset()) -> bool:
    return day.weekday() in weekdays and day not in skip


MAX_SEARCH_DAYS = 366 + 7   # a year of vacation, plus a week


def next_occurrence(on_or_after: date, weekdays: list[int], skip=frozenset()) -> date | None:
    for i in range(MAX_SEARCH_DAYS if skip else 7):
        day = on_or_after + timedelta(days=i)
        if is_scheduled(day, weekdays, skip):
            return day
    return None


def rotation_index(start_date: date, offset: int, weekdays: list[int], n: int, day: date,
                   skip=frozenset()) -> int:
    """Index into the assignee list for `day` (assumes day is a scheduled day)."""
    return (offset + count_occurrences(start_date, day, weekdays, skip)) % n


def assignee_on(start_date: date, offset: int, weekdays: list[int], assignees: list, day: date,
                skip=frozenset()):
    """Who does this rotating chore on `day`, or None if it isn't scheduled that day."""
    if not assignees or not is_scheduled(day, weekdays, skip):
        return None
    return assignees[rotation_index(start_date, offset, weekdays, len(assignees), day, skip)]


def next_up(start_date: date, offset: int, weekdays: list[int], assignees: list, today: date,
            skip=frozenset()):
    """(person, date) for the next scheduled day on or after today, or (None, None)."""
    day = next_occurrence(today, weekdays, skip)
    if day is None or not assignees:
        return None, None
    return assignee_on(start_date, offset, weekdays, assignees, day, skip), day


def upcoming(start_date: date, offset: int, weekdays: list[int], assignees: list,
             today: date, count: int, skip=frozenset()):
    """The next `count` (date, person) turns starting from today."""
    turns = []
    day = next_occurrence(today, weekdays, skip)
    while day is not None and len(turns) < count:
        turns.append((day, assignee_on(start_date, offset, weekdays, assignees, day, skip)))
        day = next_occurrence(day + timedelta(days=1), weekdays, skip)
    return turns
