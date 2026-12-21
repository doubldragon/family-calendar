"""Pure rotation rules (app/chores.py)."""

import random
from datetime import date, timedelta

import pytest

from app import chores as r

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)
# 2026-12-02 is a Wednesday; 2026-12-07 a Monday.
WED_DEC_2 = date(2026, 12, 2)
MON_DEC_7 = date(2026, 12, 7)


def brute_count(start, end, weekdays):
    if end < start:
        return -brute_count(end, start, weekdays)
    return sum(1 for i in range((end - start).days)
               if (start + timedelta(days=i)).weekday() in weekdays)


def test_count_occurrences_matches_brute_force():
    rng = random.Random(42)
    for _ in range(500):
        start = date(2026, 1, 1) + timedelta(days=rng.randint(0, 400))
        end = start + timedelta(days=rng.randint(-60, 60))
        weekdays = sorted(rng.sample(range(7), rng.randint(1, 7)))
        assert r.count_occurrences(start, end, weekdays) == brute_count(start, end, weekdays)


def test_monday_only_rotates_weekly():
    people = ["A", "B", "C"]
    # Created on a Wednesday: first person is up the following Monday.
    assert r.assignee_on(WED_DEC_2, 0, [MON], people, WED_DEC_2) is None
    mondays = [MON_DEC_7 + timedelta(weeks=i) for i in range(5)]
    assert [r.assignee_on(WED_DEC_2, 0, [MON], people, d) for d in mondays] == ["A", "B", "C", "A", "B"]
    # Not shown on other days
    assert r.assignee_on(WED_DEC_2, 0, [MON], people, MON_DEC_7 + timedelta(days=1)) is None


def test_multi_weekday_advances_per_occurrence():
    people = ["A", "B"]
    days = [MON_DEC_7 + timedelta(days=i) for i in range(14)]
    turns = [(d.weekday(), r.assignee_on(MON_DEC_7, 0, [MON, WED, FRI], people, d))
             for d in days if r.is_scheduled(d, [MON, WED, FRI])]
    assert turns == [(MON, "A"), (WED, "B"), (FRI, "A"), (MON, "B"), (WED, "A"), (FRI, "B")]


def test_created_on_a_scheduled_day_starts_today():
    assert r.assignee_on(MON_DEC_7, 0, [MON], ["A", "B"], MON_DEC_7) == "A"


def test_offset_picks_who_starts():
    assert r.assignee_on(MON_DEC_7, 2, [MON], ["A", "B", "C"], MON_DEC_7) == "C"
    assert r.assignee_on(MON_DEC_7, 2, [MON], ["A", "B", "C"], MON_DEC_7 + timedelta(weeks=1)) == "A"


def test_every_day_rotation_wraps():
    people = ["A", "B", "C"]
    got = [r.assignee_on(MON_DEC_7, 0, list(range(7)), people, MON_DEC_7 + timedelta(days=i))
           for i in range(7)]
    assert got == ["A", "B", "C", "A", "B", "C", "A"]


def test_past_dates_run_backwards_consistently():
    people = ["A", "B", "C"]
    before = [r.assignee_on(MON_DEC_7, 0, [MON], people, MON_DEC_7 - timedelta(weeks=i))
              for i in range(1, 4)]
    assert before == ["C", "B", "A"]


def test_next_up_and_upcoming():
    person, day = r.next_up(WED_DEC_2, 0, [MON], ["A", "B"], WED_DEC_2)
    assert (person, day) == ("A", MON_DEC_7)
    assert r.upcoming(WED_DEC_2, 0, [MON], ["A", "B"], WED_DEC_2, 3) == [
        (MON_DEC_7, "A"), (MON_DEC_7 + timedelta(weeks=1), "B"), (MON_DEC_7 + timedelta(weeks=2), "A")]
    assert r.next_up(WED_DEC_2, 0, [], ["A"], WED_DEC_2) == (None, None)


@pytest.mark.parametrize("weekdays, text", [
    ([0, 1, 2, 3, 4, 5, 6], "Every day"),
    ([0, 1, 2, 3, 4], "Weekdays"),
    ([5, 6], "Weekends"),
    ([0, 2, 4], "Mon, Wed, Fri"),
])
def test_describe_weekdays(weekdays, text):
    assert r.describe_weekdays(weekdays) == text


def test_parse_weekdays_ignores_junk():
    assert r.parse_weekdays("4,0,0,9,x,2") == [0, 2, 4]
    assert r.parse_weekdays(None) == []


# --- Vacations: skipped days aren't turns -------------------------------------------

def vacation(first, last):
    return {first + timedelta(days=i) for i in range((last - first).days + 1)}


def test_vacation_pauses_the_rotation():
    people = ["A", "B", "C"]
    every_day = list(range(7))
    away = vacation(date(2026, 12, 10), date(2026, 12, 11))
    turn = lambda d: r.assignee_on(WED_DEC_2, 0, every_day, people, d, away)   # noqa: E731
    # B had the 9th, so C is up next, whenever that is
    assert [turn(date(2026, 12, d)) for d in range(7, 14)] == ["C", "A", "B", None, None, "C", "A"]
    assert r.assignee_on(WED_DEC_2, 0, every_day, people, date(2026, 12, 12)) == "B"   # no vacation


def test_count_occurrences_with_skip_matches_brute_force():
    rng = random.Random(7)
    for _ in range(300):
        start = date(2026, 1, 1) + timedelta(days=rng.randint(0, 400))
        end = start + timedelta(days=rng.randint(-60, 60))
        weekdays = sorted(rng.sample(range(7), rng.randint(1, 7)))
        skip = {start + timedelta(days=rng.randint(-70, 70)) for _ in range(rng.randint(0, 20))}
        lo, hi, sign = (start, end, 1) if start <= end else (end, start, -1)
        expected = sign * sum(1 for i in range((hi - lo).days)
                              if (d := lo + timedelta(days=i)).weekday() in weekdays and d not in skip)
        assert r.count_occurrences(start, end, weekdays, skip) == expected


def test_next_up_and_upcoming_jump_a_long_vacation():
    away = vacation(date(2026, 12, 8), date(2027, 1, 20))          # six weeks
    assert r.next_up(MON_DEC_7, 0, [MON], ["A", "B"], date(2026, 12, 8), away) == ("B", date(2027, 1, 25))
    assert r.upcoming(MON_DEC_7, 0, [MON, THU], ["A", "B"], MON_DEC_7, 3, away) == [
        (MON_DEC_7, "A"), (date(2027, 1, 21), "B"), (date(2027, 1, 25), "A")]
    assert r.next_occurrence(MON_DEC_7, [MON], vacation(MON_DEC_7, date(2028, 1, 1))) is None
