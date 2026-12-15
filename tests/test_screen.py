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
