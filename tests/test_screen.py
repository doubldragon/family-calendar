"""Monitor on/off schedule."""

import subprocess
import sys
from datetime import time

import pytest

from app.screen import screen_should_be_on


@pytest.mark.parametrize("now, expected", [
    (time(22, 59), True),
    (time(23, 0), False),
    (time(2, 0), False),
    (time(6, 29), False),
    (time(6, 30), True),
    (time(12, 0), True),
])
def test_overnight_period(now, expected):
    assert screen_should_be_on(now, "23:00", "06:30") is expected


@pytest.mark.parametrize("now, expected", [
    (time(0, 59), True), (time(1, 0), False), (time(4, 59), False), (time(5, 0), True),
])
def test_same_day_period(now, expected):
    assert screen_should_be_on(now, "01:00", "05:00") is expected


def test_equal_times_never_off():
    assert screen_should_be_on(time(3, 0), "06:00", "06:00") is True


def test_cli_prints_state(tmp_path):
    (tmp_path / "settings.toml").write_text('screen_off = "00:00"\nscreen_on = "23:59"\n')
    out = subprocess.run([sys.executable, "-m", "app.screen"], capture_output=True, text=True,
                         env={"FAMCAL_DATA_DIR": str(tmp_path), "PATH": ""}, check=True)
    assert out.stdout.strip() in {"on", "off"}

    (tmp_path / "settings.toml").write_text('screen_off = "late"\n')
    out = subprocess.run([sys.executable, "-m", "app.screen"], capture_output=True, text=True,
                         env={"FAMCAL_DATA_DIR": str(tmp_path), "PATH": ""}, check=True)
    assert out.stdout.strip() == "on" and "screen_off" in out.stderr


# --- Vacations: off from noon on the first day to noon on the last ---------------------

from datetime import date, datetime  # noqa: E402

from app.screen import screen_on_at  # noqa: E402

TRIP = [(date(2026, 12, 26), date(2026, 12, 28))]


@pytest.mark.parametrize("when, expected", [
    ("2026-12-26 11:59", True),    # first morning: normal
    ("2026-12-26 12:00", False),
    ("2026-12-27 09:00", False),   # middle day
    ("2026-12-28 11:59", False),
    ("2026-12-28 12:00", True),    # last afternoon: normal
    ("2026-12-28 23:30", False),   # ... until the nightly schedule turns it off
    ("2026-12-29 09:00", True),
])
def test_vacation(when, expected):
    assert screen_on_at(datetime.fromisoformat(when), "23:00", "06:30", TRIP) is expected


def test_one_day_and_overlapping_vacations():
    one_day = [(date(2026, 12, 26), date(2026, 12, 26))]
    assert all(screen_on_at(datetime(2026, 12, 26, h), "23:00", "06:30", one_day) for h in (9, 12, 15))
    both = TRIP + [(date(2026, 12, 28), date(2026, 12, 30))]      # back on the 28th, away again
    assert not screen_on_at(datetime(2026, 12, 28, 15), "23:00", "06:30", both)
    assert screen_on_at(datetime(2026, 12, 30, 12), "23:00", "06:30", both)


def run_cli(tmp_path):
    return subprocess.run([sys.executable, "-m", "app.screen"], capture_output=True, text=True,
                          env={"FAMCAL_DATA_DIR": str(tmp_path), "PATH": ""}, check=True)


def test_cli_reads_vacations(tmp_path):
    import sqlite3
    from app import db
    (tmp_path / "settings.toml").write_text('screen_off = "00:00"\nscreen_on = "00:00"\n')   # never off at night
    conn = db.connect(tmp_path / "app.db")
    db.migrate(conn)
    with conn:
        conn.execute("INSERT INTO vacations (name, start_date, end_date) VALUES ('Away', '2000-01-01', '2999-01-01')")
    conn.close()
    assert run_cli(tmp_path).stdout.strip() == "off"
    # A database the script can't read (here: no vacations table) means the nightly schedule only
    (tmp_path / "app.db").unlink()
    sqlite3.connect(tmp_path / "app.db").close()
    out = run_cli(tmp_path)
    assert out.stdout.strip() == "on" and "vacations" in out.stderr
