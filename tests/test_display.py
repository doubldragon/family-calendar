"""Display page, /api/display, and dev-only options."""

import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app import clock, ics, models
from app.db import connect
from app.routes.display import week_grid

LAYOUT_JS = Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "display.js"


def seed(app):
    """Two members, a rotating chore, a dated chore, member + shared + hidden calendars."""
    with app.test_request_context():
        a = models.create_member("Alex", "#e6194b")
        b = models.create_member("Blair", "#000075")
        models.create_rotating_chore("Dishes", [a, b], list(range(7)), a, date(2026, 12, 7))
        models.create_dated_chores("Rake", [a, b], [date(2026, 12, 9)])
        models.set_shared_color("#469990")
        mine = models.create_calendar("Alex cal", "https://x/a", a)
        shared = models.create_calendar("Family", "https://x/f", None)
        hidden = models.create_calendar("Hidden", "https://x/h", b)
        models.update_calendar(hidden, "Hidden", "https://x/h", b, False)
        from app.db import get_db
        db = get_db()
        ics.store_events(db, mine, [
            {"uid": "1", "summary": "Piano", "all_day": False, "start": "2026-12-08T16:00", "end": "2026-12-08T16:30"},
            {"uid": "2", "summary": "Way before", "all_day": False, "start": "2026-10-01T10:00", "end": "2026-10-01T11:00"},
            {"uid": "3", "summary": "Into grid", "all_day": True, "start": "2026-11-27", "end": "2026-12-02"},
        ])
        ics.store_events(db, shared, [
            {"uid": "4", "summary": "Trip", "all_day": True, "start": "2026-12-20", "end": "2026-12-28"},
        ])
        ics.store_events(db, hidden, [
            {"uid": "5", "summary": "Secret", "all_day": False, "start": "2026-12-08T09:00", "end": "2026-12-08T10:00"},
        ])


# --- Server -----------------------------------------------------------------

@pytest.mark.parametrize("day, weeks, expected", [
    (date(2026, 12, 15), 5, (date(2026, 12, 13), date(2027, 1, 17))),  # Tue -> that Sunday
    (date(2026, 12, 13), 5, (date(2026, 12, 13), date(2027, 1, 17))),  # Sunday starts itself
    (date(2026, 12, 19), 5, (date(2026, 12, 13), date(2027, 1, 17))),  # Saturday: same week
    (date(2026, 12, 20), 3, (date(2026, 12, 20), date(2027, 1, 10))),
    (date(2026, 12, 15), 1, (date(2026, 12, 13), date(2026, 12, 27))),  # clamped to 2
    (date(2026, 12, 15), 99, (date(2026, 12, 13), date(2027, 2, 7))),   # clamped to 8
])
def test_week_grid_starts_with_current_week(day, weeks, expected):
    start, end = week_grid(day, weeks)
    assert (start, end) == expected
    assert start <= day < start + timedelta(days=7)
    assert start.weekday() == 6


def test_grid_stays_inside_fetch_window():
    """Even the longest grid must be covered by the cached ICS window."""
    day = date(2026, 1, 1)
    for _ in range(400):
        start, end = week_grid(day, 8)
        f_start, f_end = ics.fetch_window(day)
        assert f_start <= start and end <= f_end, day
        day += timedelta(days=1)


def test_parse_override():
    assert clock.parse_override("2026-12-07", "23:59") == datetime(2026, 12, 7, 23, 59)
    assert clock.parse_override("2026-12-07", None).date() == date(2026, 12, 7)
    assert clock.parse_override(None, "06:30").time().strftime("%H:%M") == "06:30"
    assert clock.parse_override("garbage", "25:99") is None
    assert clock.parse_override(None, None) is None


def test_display_page_is_public(client):
    resp = client.get("/display")
    assert resp.status_code == 200 and b"display.js" in resp.data


def test_api_display_contents(dev_app):
    seed(dev_app)
    d = dev_app.test_client().get("/api/display?date=2026-12-08&time=14:30").json
    assert d["today"] == "2026-12-08" and d["now"] == "2026-12-08T14:30:00"
    assert (d["grid_start"], d["grid_end"]) == ("2026-12-06", "2027-01-10")   # Tue Dec 8 -> week of Dec 6
    assert d["version"]

    summaries = {e["summary"]: e for e in d["events"]}
    assert set(summaries) == {"Piano", "Trip"}   # before this week, out of range, and hidden excluded
    assert summaries["Piano"]["color"] == "#e6194b" and summaries["Piano"]["who"] == "Alex"
    assert summaries["Trip"]["color"] == "#469990" and summaries["Trip"]["who"] == "Family"
    assert summaries["Trip"]["text"] in ("#000000", "#ffffff")

    # Dishes started Dec 7 with Alex -> Dec 8 is Blair (navy -> white text)
    assert len(d["chores"]) == 1
    dishes = d["chores"][0]
    assert (dishes["chore"], dishes["color"], dishes["text"], dishes["done"]) == (
        "Dishes", "#000075", "#ffffff", False)
    assert [(m["name"], m["color"], m["text"], m["done"]) for m in dishes["members"]] == [
        ("Blair", "#000075", "#ffffff", False)]
    assert "legend" not in d


def who(chore):
    return [m["name"] for m in chore["members"]]


def test_shared_chore_is_one_bar_in_the_shared_color(dev_app):
    seed(dev_app)
    d = dev_app.test_client().get("/api/display?date=2026-12-09").json
    assert [(c["chore"], who(c), c["color"]) for c in d["chores"]] == [
        ("Dishes", ["Alex"], "#e6194b"), ("Rake", ["Alex", "Blair"], "#469990")]
    assert [m["color"] for m in d["chores"][1]["members"]] == ["#e6194b", "#000075"]


def test_shared_color_defaults_to_gray(dev_app):
    with dev_app.test_request_context():
        people = [models.create_member("Alex", "#e6194b"), models.create_member("Blair", "#000075")]
        models.create_dated_chores("Rake", people, [date(2026, 12, 9)])
    d = dev_app.test_client().get("/api/display?date=2026-12-09").json
    assert [c["color"] for c in d["chores"]] == ["#6b7280"]


@pytest.mark.parametrize("day, shown", [
    ("2026-12-05", False),   # 4 days ahead
    ("2026-12-06", True),    # 3 days ahead
    ("2026-12-08", True),    # tomorrow
    ("2026-12-09", False),   # due today: in the regular list instead
    ("2026-12-10", False),   # past
])
def test_upcoming_dated_chores(dev_app, day, shown):
    seed(dev_app)
    d = dev_app.test_client().get(f"/api/display?date={day}").json
    # Only the dated chore, never the daily rotating one.
    assert [(c["chore"], who(c), c["date"]) for c in d["upcoming_chores"]] == (
        [("Rake", ["Alex", "Blair"], "2026-12-09")] if shown else [])
    assert ("Rake" in [c["chore"] for c in d["chores"]]) == (day == "2026-12-09")


def test_upcoming_chores_soonest_first(dev_app):
    seed(dev_app)
    with dev_app.test_request_context():
        alex = models.list_members()[0]["id"]
        models.create_dated_chores("Attic", [alex], [date(2026, 12, 10)])
    d = dev_app.test_client().get("/api/display?date=2026-12-08").json
    assert [c["chore"] for c in d["upcoming_chores"]] == ["Rake", "Attic"]


def test_overrides_ignored_outside_dev(app):
    d = app.test_client().get("/api/display?date=2001-01-01&time=03:00").json
    assert d["today"] == date.today().isoformat()
    page = app.test_client().get("/display?refresh=5").data
    assert b'"refreshSeconds": 60' in page or b"refreshSeconds: 60" in page


def test_refresh_override_in_dev(dev_app):
    assert b"refreshSeconds: 5" in dev_app.test_client().get("/display?refresh=5").data


def test_dev_sample_feed_only_in_dev(app, dev_app):
    assert app.test_client().get("/dev/sample/alex.ics").status_code == 404
    resp = dev_app.test_client().get("/dev/sample/alex.ics")
    assert resp.status_code == 200 and resp.mimetype == "text/calendar"
    start, end = ics.fetch_window(date.today())
    assert len(ics.parse_events(resp.data, start, end)) > 10


def test_seed_script(tmp_path):
    env = os.environ | {"FAMCAL_DATA_DIR": str(tmp_path)}
    root = Path(__file__).resolve().parent.parent
    run = lambda *a: subprocess.run([sys.executable, str(root / "scripts" / "seed_dev.py"), *a],
                                    env=env, capture_output=True, text=True)
    first = run()
    assert first.returncode == 0, first.stderr
    assert run().returncode != 0                       # refuses to double-seed
    assert run("--reset").returncode == 0
    conn = connect(tmp_path / "app.db")
    assert conn.execute("SELECT COUNT(*) FROM members").fetchone()[0] == 4
    assert conn.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] > 10

    # --history fills in past days without touching the rest, and is safe to repeat.
    count = lambda where="1": conn.execute(f"SELECT COUNT(*) FROM chore_history WHERE {where}").fetchone()[0]
    assert count() == 0
    assert run("--history", "28").returncode == 0
    total = count()
    assert total == 28 * 2 + 4 * (2 + 1 + 2)           # 2 daily chores; trash 2x, vacuum 1x, laundry 2x a week
    assert 0 < count("completed_at IS NULL") < total
    assert count("date >= date('now', 'localtime')") == 0
    assert run("--history", "28").returncode == 0
    assert count() == total
    assert conn.execute("SELECT COUNT(*) FROM members").fetchone()[0] == 4


# --- Layout (display.js, run under Node) ----------------------------------------

def run_js(expr: str):
    script = f"const L = require({json.dumps(str(LAYOUT_JS))}); console.log(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def ev(summary, start, end, all_day=False):
    return {"summary": summary, "start": start, "end": end, "all_day": all_day,
            "color": "#000000", "text": "#ffffff", "who": "X"}


def layout(events, week_start, capacity):
    expr = (f"(() => {{ const c = L.classify({json.dumps(events)});"
            f" const r = L.layoutWeek(L.toDays({json.dumps(week_start)}), c.bars, c.items, {capacity});"
            " return {bars: r.bars.map(s => [s.ev.summary, s.col, s.span, s.row, s.contLeft, s.contRight]),"
            " items: r.items.map(i => [i.ev.summary, i.col, i.row]), more: r.more.map(m => [m.col, m.row, m.count])}; })()")
    return run_js(expr)


@needs_node
def test_fmt_time():
    assert run_js("[0, 540, 990, 720, 1439].map(L.fmtTime)") == ["12a", "9a", "4:30p", "12p", "11:59p"]


@needs_node
def test_classify_rules():
    events = [
        ev("Trip", "2026-12-04", "2026-12-08", all_day=True),
        ev("One-day all day", "2026-12-04", "2026-12-05", all_day=True),
        ev("Conference", "2026-12-04T17:00", "2026-12-06T14:00"),       # 45h, multi-day -> bar
        ev("Late dinner", "2026-12-04T22:00", "2026-12-05T01:00"),      # overnight -> item
        ev("Ends at midnight", "2026-12-04T20:00", "2026-12-05T00:00"),  # item on its day
        ev("Lunch", "2026-12-04T12:00", "2026-12-04T13:00"),
    ]
    got = run_js(f"(() => {{ const c = L.classify({json.dumps(events)});"
                 " return [c.bars.map(b => [b.summary, L.fromDays(b.startDay), L.fromDays(b.endDay)]),"
                 " c.items.map(i => [i.summary, L.fromDays(i.day), i.minute])]; })()")
    bars, items = got
    assert bars == [["Trip", "2026-12-04", "2026-12-08"], ["One-day all day", "2026-12-04", "2026-12-05"],
                    ["Conference", "2026-12-04", "2026-12-07"]]
    assert items == [["Late dinner", "2026-12-04", 1320], ["Ends at midnight", "2026-12-04", 1200],
                     ["Lunch", "2026-12-04", 720]]


@needs_node
def test_bar_crossing_week_boundary_continues():
    trip = [ev("Trip", "2026-12-04", "2026-12-09", all_day=True)]   # Fri -> Tue
    first = layout(trip, "2026-11-29", 5)
    second = layout(trip, "2026-12-06", 5)
    assert first["bars"] == [["Trip", 5, 2, 0, False, True]]         # Fri-Sat, continues right
    assert second["bars"] == [["Trip", 0, 3, 0, True, False]]        # Sun-Tue, continues left


@needs_node
def test_overlapping_bars_get_separate_lanes_and_items_go_below():
    events = [
        ev("Vacation", "2026-12-07", "2026-12-12", all_day=True),   # Mon-Fri
        ev("Grandma", "2026-12-09", "2026-12-11", all_day=True),    # Wed-Thu (overlaps)
        ev("Camp", "2026-12-12", "2026-12-13", all_day=True),       # Sat: reuses lane 0
        ev("Piano", "2026-12-07T16:00", "2026-12-07T16:30"),        # Mon, below lane 0
        ev("Movie", "2026-12-09T19:00", "2026-12-09T21:00"),        # Wed, below lane 1
        ev("Soccer", "2026-12-06T09:00", "2026-12-06T10:00"),       # Sun, no bars: row 0
    ]
    r = layout(events, "2026-12-06", 6)
    assert sorted(r["bars"]) == sorted([["Vacation", 1, 5, 0, False, False],
                                        ["Grandma", 3, 2, 1, False, False],
                                        ["Camp", 6, 1, 0, False, False]])
    assert sorted(r["items"]) == sorted([["Piano", 1, 1], ["Movie", 3, 2], ["Soccer", 0, 0]])
    assert r["more"] == []


@needs_node
def test_overflow_shows_more():
    busy = [ev(f"E{i}", f"2026-12-08T{8 + i:02d}:00", f"2026-12-08T{9 + i:02d}:00") for i in range(6)]
    r = layout(busy, "2026-12-06", 4)
    assert [i[0] for i in r["items"]] == ["E0", "E1", "E2"]           # 3 lines + "+3 more"
    assert r["more"] == [[2, 3, 3]]
    # Exactly fits: no "+more"
    r = layout(busy[:4], "2026-12-06", 4)
    assert len(r["items"]) == 4 and r["more"] == []


@needs_node
def test_hidden_bars_count_toward_more():
    bars = [ev(f"Bar{i}", "2026-12-07", "2026-12-09", all_day=True) for i in range(4)]  # Mon-Tue
    r = layout(bars, "2026-12-06", 3)            # bars may use rows 0-1; row 2 is for "+more"
    assert [b[3] for b in r["bars"]] == [0, 1]
    assert r["more"] == [[1, 2, 2], [2, 2, 2]]   # Mon and Tue each say "+2 more"


# --- Event titles ---

@pytest.mark.parametrize("summary, calendar, expected", [
    ("PLD Soccer - Varsity Practice", "PLD Soccer", "Varsity Practice"),
    ("PLD Soccer District Final at Lexington Catholic", "PLD Soccer", "District Final at Lexington Catholic"),
    ("pld soccer: JV practice", "PLD Soccer", "JV practice"),
    ("PLD Soccer – banquet", "PLD Soccer", "Banquet"),          # en dash; first letter capitalized
    ("PLD Soccer", "PLD Soccer", "PLD Soccer"),                 # nothing left: keep it
    ("Dentist", "PLD Soccer", "Dentist"),
    ("Soccer with PLD Soccer", "PLD Soccer", "Soccer with PLD Soccer"),  # only a leading prefix
    ("Anything", "", "Anything"),
])
def test_strip_calendar_prefix(summary, calendar, expected):
    from app.routes.display import strip_calendar_prefix
    assert strip_calendar_prefix(summary, calendar) == expected


@pytest.mark.parametrize("summary, url, expected", [
    ("B2009/10 Gold - Practice", "https://calendar.playmetrics.com/calendars/x.ics", "Practice"),
    ("B2009/10 Gold - Tentative - Scrimmage with Lex Eagles",
     "webcal://calendar.playmetrics.com/x.ics", "Tentative - Scrimmage with Lex Eagles"),
    ("Team Party", "https://calendar.playmetrics.com/x.ics", "Team Party"),   # no prefix
    ("B2009/10 Gold - ", "https://calendar.playmetrics.com/x.ics", "B2009/10 Gold - "),
    ("Mom - Dentist", "https://p163-caldav.icloud.com/x.ics", "Mom - Dentist"),  # other feeds untouched
    ("Gold - Practice", "https://notplaymetrics.com/x.ics", "Gold - Practice"),
])
def test_strip_team_prefix(summary, url, expected):
    from app.routes.display import strip_team_prefix
    assert strip_team_prefix(summary, url) == expected


def test_api_strips_calendar_name(dev_app):
    with dev_app.test_request_context():
        a = models.create_member("Alex", "#e6194b")
        cal = models.create_calendar("PLD Soccer", "https://x/s", a)
        from app.db import get_db
        ics.store_events(get_db(), cal, [{"uid": "1", "summary": "PLD Soccer - Varsity Practice",
                                          "all_day": False, "start": "2026-12-08T16:00", "end": "2026-12-08T17:00"}])
    d = dev_app.test_client().get("/api/display?date=2026-12-08").json
    assert [e["summary"] for e in d["events"]] == ["Varsity Practice"]


@needs_node
@pytest.mark.parametrize("events, expected", [
    ([], "2026-12-19"),                                                       # last day is free
    ([ev("Game", "2026-12-19T09:00", "2026-12-19T10:00")], "2026-12-18"),     # busy: one day back
    ([ev("Trip", "2026-12-17", "2026-12-22", all_day=True)], "2026-12-16"),   # multi-day, runs off the end
    ([ev("Long", "2026-12-01", "2026-12-30", all_day=True)], "2026-12-19"),   # no free day: fewest, latest
    ([ev("Long", "2026-12-01", "2026-12-30", all_day=True),
      ev("Game", "2026-12-19T09:00", "2026-12-19T10:00")], "2026-12-18"),
])
def test_qr_day(events, expected):
    assert run_js(f"(() => {{ const c = L.classify({json.dumps(events)});"
                  " return L.fromDays(L.qrDay(L.toDays('2026-12-06'), L.toDays('2026-12-20'), c.bars, c.items)); })()"
                  ) == expected


@needs_node
def test_two_line_items_take_two_rows():
    events = [ev(f"E{i}", f"2026-12-08T{8 + i:02d}:00", f"2026-12-08T{9 + i:02d}:00") for i in range(3)]
    expr = (f"(() => {{ const c = L.classify({json.dumps(events)}); c.items[0].lines = 2;"
            " const r = L.layoutWeek(L.toDays('2026-12-06'), c.bars, c.items, CAP);"
            " return {items: r.items.map(i => [i.ev.summary, i.row, i.lines]), more: r.more.map(m => [m.col, m.row, m.count])}; })()")
    # 4 lines needed (2+1+1), capacity 4: all fit
    assert run_js(expr.replace("CAP", "4")) == {"items": [["E0", 0, 2], ["E1", 2, 1], ["E2", 3, 1]], "more": []}
    # capacity 3: rows 0-1 usable before the "+more" line -> only the 2-line item fits
    assert run_js(expr.replace("CAP", "3")) == {"items": [["E0", 0, 2]], "more": [[2, 2, 2]]}


# --- Birthdays ---------------------------------------------------------------------

def test_birthday_dates():
    from datetime import date
    assert models.birthday_in(date(2012, 2, 29), 2027) == date(2027, 2, 28)   # not a leap year
    assert models.birthday_in(date(2012, 2, 29), 2028) == date(2028, 2, 29)
    assert models.birthday_in(date(2014, 3, 4), 2026) == date(2026, 3, 4)


def test_api_birthdays(dev_app):
    with dev_app.test_request_context():
        models.create_member("Alex", "#e6194b", "2014-12-08")
        models.create_member("Blair", "#000075", "2016-01-02")    # next year, still in the grid
        models.create_member("Casey", "#ffe119", "2018-12-08")    # same day as Alex
        models.create_member("Drew", "#3cb44b")                   # no birthday
    d = dev_app.test_client().get("/api/display?date=2026-12-08").json
    assert d["birthdays"] == [
        {"date": "2026-12-08", "name": "Alex", "color": "#e6194b", "text": "#ffffff"},
        {"date": "2026-12-08", "name": "Casey", "color": "#ffe119", "text": "#000000"},
        {"date": "2027-01-02", "name": "Blair", "color": "#000075", "text": "#ffffff"},
    ]
    assert d["events"] == []                                       # a banner, not an event
    assert d["birthdays_today"] == ["Alex", "Casey"]
    assert dev_app.test_client().get("/api/display?date=2026-12-09").json["birthdays_today"] == []


@needs_node
def test_streak_bar_and_stats_turn():
    assert run_js("[0, 15, 30, 45].map(L.streakAt)") == [0, 0.5, 1, 1]
    assert run_js("[60, 120, 240, 420, 3600].map(L.statsHoldSeconds)") == [120, 120, 240, 300, 300]


@needs_node
def test_join_names():
    assert run_js('[["A"], ["A", "B"], ["A", "B", "C"]].map(L.joinNames)') == ["A", "A & B", "A, B & C"]
