"""Kiosk display, its JSON API, and the health check. No PIN required."""

import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from flask import (Blueprint, Response, abort, current_app, g, jsonify, redirect,
                   render_template, request, send_file, url_for)

from .. import clock, models, photos, themes, weather
from ..colors import text_color_for
from ..db import get_db

bp = Blueprint("display", __name__)

DEFAULT_REFRESH_SECONDS = 60


def strip_calendar_prefix(summary: str, calendar_name: str) -> str:
    """'PLD Soccer - Varsity Practice' on calendar 'PLD Soccer' -> 'Varsity Practice'.

    Many feeds repeat the calendar's name in every title, which wastes the little
    room a day cell has. Titles that are only the calendar name are left alone.
    """
    if not summary or not calendar_name:
        return summary
    match = re.match(rf"\s*{re.escape(calendar_name.strip())}\s*[-–—:|·]*\s*", summary, re.IGNORECASE)
    if match and match.end() < len(summary):
        rest = summary[match.end():]
        return rest[0].upper() + rest[1:]
    return summary


def strip_team_prefix(summary: str, url: str) -> str:
    """PlayMetrics titles start with the team: 'B2009/10 Gold - Practice' -> 'Practice'.

    Only feeds from playmetrics.com, and only up to the first ' - ', so
    'Gold - Tentative - Scrimmage' keeps 'Tentative - Scrimmage'.
    """
    host = urlsplit(url or "").hostname or ""
    if summary and (host == "playmetrics.com" or host.endswith(".playmetrics.com")):
        _, sep, rest = summary.partition(" - ")
        if sep and rest.strip():
            return rest.strip()
    return summary


def clean_title(summary: str, calendar_name: str, url: str) -> str:
    return strip_calendar_prefix(strip_team_prefix(summary, url), calendar_name)


@bp.before_request
def dev_overrides():
    """Dev only: ?date=YYYY-MM-DD and ?time=HH:MM pretend it's another moment."""
    if current_app.config["DEV"]:
        g.fake_now = clock.parse_override(request.args.get("date"), request.args.get("time"))


MIN_WEEKS, MAX_WEEKS = 2, 8   # max keeps the grid inside the ICS fetch window


def week_grid(day: date, weeks: int) -> tuple[date, date]:
    """Rolling grid: starts on the Sunday of `day`'s week, `weeks` rows long (end exclusive)."""
    weeks = min(MAX_WEEKS, max(MIN_WEEKS, int(weeks)))
    start = day - timedelta(days=(day.weekday() + 1) % 7)   # back to Sunday
    return start, start + timedelta(weeks=weeks)


@bp.route("/")
def root():
    return redirect(url_for("display.display"))


@bp.route("/display")
def display():
    refresh = DEFAULT_REFRESH_SECONDS
    photo_seconds = None   # dev only: ?photo_seconds=5 to watch the slideshow change
    if current_app.config["DEV"]:
        if request.args.get("refresh", "").isdigit():
            refresh = max(1, int(request.args["refresh"]))
        if request.args.get("photo_seconds", "").isdigit():
            photo_seconds = max(1, int(request.args["photo_seconds"]))
    return render_template(
        "display.html",
        calendar_width_pct=current_app.config["SETTINGS"]["calendar_width_pct"],
        refresh_seconds=refresh,
        photo_seconds=photo_seconds,
        theme_preview=request.args.get("theme_preview", ""),
        dev=current_app.config["DEV"],
    )


@bp.route("/api/display")
def api_display():
    now = clock.now()
    today = now.date()
    grid_start, grid_end = week_grid(today, current_app.config["SETTINGS"]["calendar_weeks"])

    events = [{
        "start": e["start"],
        "end": e["end"] or e["start"],
        "all_day": bool(e["all_day"]),
        "summary": clean_title(e["summary"], e["calendar"], e["url"]),
        "who": e["member"] or e["calendar"],
        "color": e["color"],
        "text": text_color_for(e["color"]),
    } for e in models.events_between(grid_start.isoformat(), grid_end.isoformat())]
    # Shown as a banner in the day's header, not as an event.
    birthdays = models.birthdays_between(grid_start, grid_end)

    chores = [{
        "chore": bar["chore"],
        "member": bar["member"]["name"],
        "color": bar["member"]["color"],
        "text": text_color_for(bar["member"]["color"]),
    } for bar in models.chores_for_day(today)]

    return jsonify(
        version=current_app.config["BOOT_ID"],
        now=now.isoformat(),
        today=today.isoformat(),
        grid_start=grid_start.isoformat(),
        grid_end=grid_end.isoformat(),
        events=events,
        chores=chores,
        birthdays=[{"date": day.isoformat(), "name": m["name"], "color": m["color"],
                    "text": text_color_for(m["color"])} for m, day in birthdays],
        birthdays_today=[m["name"] for m, day in birthdays if day == today],
        weather=weather.for_display(get_db()),
        theme=_theme(today),
        photos={
            "interval_seconds": photos.get_interval_minutes(get_db()) * 60,
            "items": [{"id": p["id"], "url": url_for("display.photo", photo_id=p["id"]), "cached": p["cached"]}
                      for p in photos.for_display(get_db())],
        },
    )


def _theme(today):
    """Today's colors, or a month's colors with ?theme_preview=YYYY-MM (admin Preview link)."""
    settings = themes.load(get_db())
    preview = re.fullmatch(r"(\d{4})-(\d{2})", request.args.get("theme_preview", ""))
    if preview and 1 <= int(preview[2]) <= 12:
        theme = themes.month_theme(int(preview[1]), int(preview[2]), settings)
        return {k: theme[k] for k in ("key", "label", *themes.COLOR_FIELDS)} | {"reason": "preview"}
    return themes.theme_for_day(today, settings)


@bp.route("/photos/<int:photo_id>.jpg")
def photo(photo_id):
    """A slideshow photo, fetched from the album on first request.

    503 when the album's service can't be reached (no internet): the display shows a photo
    the Pi already has instead. 422 when just this photo can't be fetched: the display
    moves on to the next one."""
    try:
        path = photos.get_photo(get_db(), photo_id, photos.photo_root(current_app.config["DATA_DIR"]))
    except photos.AlbumError as exc:
        current_app.logger.warning("Photo %s: %s", photo_id, exc)
        status = 503 if isinstance(exc, photos.AlbumUnreachable) else 422
        return Response(str(exc), status=status, mimetype="text/plain")
    if path is None:
        abort(404)
    # max_age=0: the browser re-asks each time, so the server knows what was shown recently
    return send_file(path, mimetype="image/jpeg", max_age=0)


@bp.route("/dev/sample/<name>.ics")
def dev_sample(name):
    """Dev only: generated sample feeds used by scripts/seed_dev.py."""
    if not current_app.config["DEV"]:
        abort(404)
    from ..dev_sample import sample_ics
    return Response(sample_ics(name, date.today()), mimetype="text/calendar")


@bp.route("/healthz")
def healthz():
    """Used by the auto-updater to confirm the app came back up."""
    try:
        version = get_db().execute("PRAGMA user_version").fetchone()[0]
    except Exception as exc:  # noqa: BLE001 - report any DB failure
        return jsonify(status="error", error=str(exc)), 500
    return jsonify(status="ok", schema_version=version)
