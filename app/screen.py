"""Monitor schedule: should the screen be on right now?

deploy/screen.sh runs `python -m app.screen` every minute and switches the monitor
when the answer changes. Times come from screen_off / screen_on in settings.toml.
"""

import sys
from datetime import datetime, time


def parse_hhmm(text: str) -> time:
    hours, minutes = str(text).strip().split(":")
    return time(int(hours), int(minutes))


def screen_should_be_on(now: time, off: str, on: str) -> bool:
    """True if `now` is outside the off period [off, on). Handles periods that cross
    midnight (23:00 -> 06:30) and ones that don't (01:00 -> 05:00). Equal times = never off."""
    off_t, on_t = parse_hhmm(off), parse_hhmm(on)
    if off_t == on_t:
        return True
    if off_t < on_t:
        return not (off_t <= now < on_t)
    return on_t <= now < off_t


def main() -> int:
    from .config import data_dir, load_settings
    settings = load_settings(data_dir())
    try:
        on = screen_should_be_on(datetime.now().time(), settings["screen_off"], settings["screen_on"])
    except (ValueError, TypeError):
        print("on")   # bad setting: leave the screen on rather than dark
        print("settings.toml: screen_off / screen_on must look like \"23:00\"", file=sys.stderr)
        return 0
    print("on" if on else "off")
    return 0


if __name__ == "__main__":
    sys.exit(main())
