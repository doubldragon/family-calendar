"""Background jobs: calendar refresh every N minutes (and once at startup).

Runs inside the web process. On the Pi gunicorn must use a single worker
(threads are fine) so only one scheduler exists.
"""

import logging
import os
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from . import clock, ics, photos, screen, weather
from .db import connect

log = logging.getLogger(__name__)
_scheduler = None


def refresh_calendars(db_path):
    conn = connect(db_path)
    try:
        ics.refresh_all(conn, clock.today())
    except Exception:  # noqa: BLE001 - never let the job thread die
        log.exception("Calendar refresh failed")
    finally:
        conn.close()


def refresh_weather(db_path, units):
    conn = connect(db_path)
    try:
        weather.refresh(conn, units)
    except Exception:  # noqa: BLE001
        log.exception("Weather refresh failed")
    finally:
        conn.close()


def screen_is_on(conn, settings) -> bool:
    """What the screen schedule says right now (nightly hours and vacations)."""
    try:
        return screen.screen_on_at(datetime.now(), settings["screen_off"], settings["screen_on"],
                                   screen.read_vacations(conn))
    except (ValueError, TypeError):
        return True


def refresh_photos(db_path, root, settings):
    conn = connect(db_path)
    try:
        if not screen_is_on(conn, settings):
            return   # nothing to show it on; the album is checked again within the hour
        photos.sync_all(conn, root)
    except Exception:  # noqa: BLE001
        log.exception("Photo refresh failed")
    finally:
        conn.close()


def should_start(app) -> bool:
    if app.config.get("TESTING") or os.environ.get("FAMCAL_NO_SCHEDULER") == "1":
        return False
    # With `flask run --debug`, the reloader runs the app twice; only start in the child.
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return False
    return True


def start(app):
    global _scheduler
    if _scheduler is not None or not should_start(app):
        return
    minutes = max(1, int(app.config["SETTINGS"]["calendar_refresh_minutes"]))
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(
        refresh_calendars, "interval", minutes=minutes, args=[app.config["DATABASE"]],
        id="refresh_calendars", next_run_time=datetime.now() + timedelta(seconds=2),
        max_instances=1, coalesce=True,
    )
    _scheduler.add_job(
        refresh_weather, "interval", minutes=weather.REFRESH_MINUTES,
        args=[app.config["DATABASE"], app.config["SETTINGS"]["weather_units"]],
        id="refresh_weather", next_run_time=datetime.now() + timedelta(seconds=3),
        max_instances=1, coalesce=True,
    )
    _scheduler.add_job(
        refresh_photos, "interval", minutes=photos.REFRESH_MINUTES,
        args=[app.config["DATABASE"], photos.photo_root(app.config["DATA_DIR"]), app.config["SETTINGS"]],
        id="refresh_photos", next_run_time=datetime.now() + timedelta(seconds=20),
        max_instances=1, coalesce=True,
    )
    _scheduler.start()
    log.info("Scheduler started: calendars refresh every %d min", minutes)
