"""Kiosk display and health check (no PIN), and the chores page for phones (each member's own PIN)."""

import io
import re
import socket
from datetime import date, timedelta
from urllib.parse import urlsplit

import segno
from flask import (Blueprint, Response, abort, current_app, g, jsonify, redirect,
                   render_template, request, send_file, url_for)
from werkzeug.security import generate_password_hash

from .. import auth, avatars, clock, models, photos, screen, themes, weather
from ..colors import text_color_for
from ..db import get_db

bp = Blueprint("display", __name__)

DEFAULT_REFRESH_SECONDS = 60
UPCOMING_CHORE_DAYS = 3   # how far ahead specific-date chores are announced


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
    stats_seconds = None   # dev only: ?stats_seconds=20 to show the chore stats that often
    if current_app.config["DEV"]:
        if request.args.get("refresh", "").isdigit():
            refresh = max(1, int(request.args["refresh"]))
        if request.args.get("photo_seconds", "").isdigit():
            photo_seconds = max(1, int(request.args["photo_seconds"]))
        if request.args.get("stats_seconds", "").isdigit():
            stats_seconds = max(1, int(request.args["stats_seconds"]))
    return render_template(
        "display.html",
        calendar_width_pct=current_app.config["SETTINGS"]["calendar_width_pct"],
        refresh_seconds=refresh,
        photo_seconds=photo_seconds,
        stats_seconds=stats_seconds,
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
    events[:0] = _vacation_events(grid_start, grid_end)
    # Shown as a banner in the day's header, not as an event.
    birthdays = models.birthdays_between(grid_start, grid_end)

    upcoming = [_chore_bar(bar, _shared_color()) | {"date": bar["date"].isoformat()}
                for bar in models.upcoming_dated_chores(today, UPCOMING_CHORE_DAYS)]

    return jsonify(
        version=current_app.config["BOOT_ID"],
        screen_on=_screen_on(now),   # the slideshow pauses while the screen is off
        now=now.isoformat(),
        today=today.isoformat(),
        grid_start=grid_start.isoformat(),
        grid_end=grid_end.isoformat(),
        events=events,
        chores=_todays_chores(today),
        chores_url=_chores_url(),
        upcoming_chores=upcoming,
        birthdays=[{"date": day.isoformat(), "name": m["name"], "color": m["color"],
                    "text": text_color_for(m["color"])} for m, day in birthdays],
        birthdays_today=[m["name"] for m, day in birthdays if day == today],
        weather=weather.for_display(get_db()),
        theme=_theme(today),
        chore_stats=_chore_stats(today),
        photos={
            "interval_seconds": photos.get_interval_minutes(get_db()) * 60,
            "items": [{"id": p["id"], "url": url_for("display.photo", photo_id=p["id"]), "cached": p["cached"]}
                      for p in photos.for_display(get_db())],
        },
    )


# --- Chores (phone page and completions) ---------------------------------------

@bp.route("/chores")
def chores():
    """Phone page: pick who you are and enter your PIN. chores.js then loads chores_view()
    with the token the phone has saved, so this page itself shows nobody's chores."""
    members = [{"id": m["id"], "name": m["name"], "color": m["color"],
                "text": text_color_for(m["color"]), "has_pin": m["pin_hash"] is not None}
               for m in models.list_members()]
    return render_template("chores.html", members=members, picture_types=avatars.ACCEPT,
                           picture_max_bytes=avatars.MAX_UPLOAD_BYTES, has_admin=auth.pin_is_set(),
                           theme=_theme(clock.today()))


@bp.route("/chores/sign-in", methods=["POST"])
def chores_sign_in():
    """Body: {"who": 1 or "admin", "pin": "1234", "create": false} -> {"token": ...} to keep on the phone.

    "create" chooses a PIN for a member who has none. 409 with "has_pin" if the page was out of
    date about that. JSON only, like chore_done().
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("pin"), str):
        abort(400)
    who, pin = body.get("who"), body["pin"]
    member = None
    if who == "admin":
        if not auth.pin_is_set():
            abort(404)
    elif type(who) is int:
        member = models.get_member(who) or abort(404)
        has_pin = member["pin_hash"] is not None
        if has_pin == bool(body.get("create")):
            return jsonify(has_pin=has_pin, error="You already have a PIN. Enter it here." if has_pin
                           else "Your PIN was removed. Choose a new one."), 409
        if not has_pin:
            if not auth.PIN_RE.match(pin):
                return jsonify(error=auth.PIN_RULE), 400
            models.set_member_pin(who, generate_password_hash(pin))
            return jsonify(token=auth.device_token(models.get_member(who)))
    else:
        abort(400)
    error = auth.pin_error(pin, member)
    if error:
        return jsonify(error=error), 403
    return jsonify(token=auth.device_token(member))


@bp.route("/chores/view")
def chores_view():
    """The signed-in part of the page (HTML): a member's own chores and stats, or everyone's for
    an admin (an admin member's own come first). Today's chores have one row per person; tomorrow's are read-only."""
    user = auth.signed_in_user() or abort(401)
    admin = auth.is_admin(user)
    own_id = None if user == "admin" else user["id"]

    def mine(member_id):
        return admin or member_id == own_id

    today = clock.today()
    shared = _shared_color()
    rows = [(bar, member) for bar in (_chore_bar(b, shared) for b in models.chores_for_day(today))
            for member in bar["members"] if mine(member["id"])]
    rows.sort(key=lambda row: row[1]["id"] != own_id)
    tomorrow = [_chore_bar(b, shared) for b in models.chores_for_day(today + timedelta(days=1))
                if any(mine(m["id"]) for m in b["members"])]
    _record_missed(today)
    stats = [s | {"text": text_color_for(s["member"]["color"]), "avatar": avatar_url(s["member"])}
             for s in models.chore_stats(today, months=1)["members"] if mine(s["member"]["id"])]
    stats.sort(key=lambda s: s["member"]["id"] != own_id)
    who = ({"name": "Admin"} if user == "admin" else
           {"name": user["name"], "color": user["color"], "text": text_color_for(user["color"]),
            "avatar": avatar_url(user)})
    resp = current_app.make_response(render_template(
        "_chores_view.html", who=who, admin=admin, today=today, rows=rows, tomorrow=tomorrow, stats=stats))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/chores/picture", methods=["POST", "DELETE"])
def my_picture():
    """The signed-in member's own picture. POST: the image file itself is the body. DELETE removes it."""
    user = auth.signed_in_user() or abort(401)
    if user == "admin":
        abort(403)   # not a member: there's no circle to put it in
    image = None
    if request.method == "POST":
        try:
            image = avatars.make_avatar(request.stream)
        except avatars.AvatarError as exc:
            return jsonify(error=str(exc)), 400
    models.set_avatar(user["id"], image)
    return "", 204


@bp.app_template_global()
def avatar_url(member):
    """Address of a member's picture, or None. It changes with the picture, so browsers can keep it."""
    return url_for("display.avatar", member_id=member["id"], v=member["avatar"]) if member["avatar"] else None


@bp.route("/avatars/<int:member_id>.jpg")
def avatar(member_id):
    image = models.get_avatar(member_id) or abort(404)
    return Response(image, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@bp.route("/api/chores")
def api_chores():
    """Just today's chores: the display polls this often so checks show up quickly."""
    today = clock.today()
    return jsonify(today=today.isoformat(), chores=_todays_chores(today))


@bp.route("/api/chores/<int:chore_id>/done", methods=["PUT"])
def chore_done(chore_id):
    """Body: {"member_id": 1, "date": "2026-12-16", "done": true}. Only today can be changed,
    by the member themselves or an admin.

    JSON only: a browser won't send that from another website without permission.
    """
    user = auth.signed_in_user() or abort(401)
    body = request.get_json(silent=True)
    if (not isinstance(body, dict) or type(body.get("member_id")) is not int
            or type(body.get("done")) is not bool):
        abort(400)
    if not auth.is_admin(user) and user["id"] != body["member_id"]:
        abort(403)
    now = clock.now()
    # The date is the one the page was showing: it may have been left open since yesterday.
    if body.get("date") != now.date().isoformat() or not models.set_chore_done(
            chore_id, body["member_id"], now.date(), body["done"], now):
        return jsonify(error="The chore list has changed."), 409
    return jsonify(done=body["done"])


@bp.route("/chores-qr.svg")
def chores_qr():
    url = _chores_url() or abort(404)
    out = io.BytesIO()
    segno.make(url, error="l", micro=False).save(out, kind="svg", border=2, dark="#000", light="#fff",
                                                 omitsize=True, xmldecl=False)
    return Response(out.getvalue(), mimetype="image/svg+xml", headers={"Cache-Control": "no-cache"})


def _lan_ip():
    """This machine's address on the home network, or None when it has no network."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))   # UDP: picks the outgoing address, sends nothing
            return s.getsockname()[0]
        except OSError:
            return None


def _chores_url():
    """Address of the chores page for phones. By IP, because the kiosk only knows
    'localhost' and not every network or phone can look up the Pi's .local name."""
    ip = _lan_ip()
    port = urlsplit(request.host_url).port
    return f"http://{ip}{f':{port}' if port else ''}{url_for('display.chores')}" if ip else None


def _vacation_events(grid_start, grid_end):
    """Vacations as all-day events in the shared color (end date exclusive, like ICS)."""
    color = _shared_color()
    return [{"start": v["start_date"].isoformat(),
             "end": (v["end_date"] + timedelta(days=1)).isoformat(),
             "all_day": True, "summary": v["name"], "who": "Vacation",
             "color": color, "text": text_color_for(color)}
            for v in models.list_vacations()
            if v["start_date"] < grid_end and v["end_date"] >= grid_start]


def _screen_on(now):
    settings = current_app.config["SETTINGS"]
    vacations = [(v["start_date"], v["end_date"]) for v in models.list_vacations()]
    try:
        return screen.screen_on_at(now, settings["screen_off"], settings["screen_on"], vacations)
    except (ValueError, TypeError):
        return not screen.on_vacation(now, vacations)   # bad setting: screen.py leaves it on


def _shared_color():
    return models.shared_color()


def _todays_chores(today):
    """Today's bars for the display: unfinished first, then finished, each by name."""
    shared = _shared_color()
    return sorted((_chore_bar(bar, shared) for bar in models.chores_for_day(today)),
                  key=lambda bar: bar["done"])


def _record_missed(today):
    """Count yesterday's missed chores even if the nightly job didn't run (not on a pretend date)."""
    if g.get("fake_now") is None:
        models.record_chore_history(today)


def _chore_stats(today):
    """Streak and recent percentage of the members picked on the Stats page, longest streak
    first. None when switched off or nobody is picked."""
    if not models.stats_on_display():
        return None
    _record_missed(today)
    stats = [{"name": s["member"]["name"], "color": s["member"]["color"],
              "text": text_color_for(s["member"]["color"]), "avatar": avatar_url(s["member"]),
              "streak": s["streak"], "percent": s["recent_percent"]}
             for s in models.chore_stats(today)["members"] if s["member"]["stats_on_display"]]
    return sorted(stats, key=lambda s: -s["streak"]) or None   # ties stay in member order


def _chore_bar(bar, shared_color):
    """One person: their color. Several: the shared color, with each person's own for their circle."""
    members = [{"id": m["id"], "name": m["name"], "color": m["color"],
                "text": text_color_for(m["color"]), "avatar": avatar_url(m), "done": m["done"]} for m in bar["members"]]
    color = members[0]["color"] if len(members) == 1 else shared_color
    return {"id": bar["id"], "chore": bar["chore"], "members": members, "color": color,
            "text": text_color_for(color), "done": all(m["done"] for m in members)}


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
