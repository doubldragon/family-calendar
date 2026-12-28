"""Admin pages (members, chores, calendars, weather, photos). PIN required."""

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template,
                   request, url_for)

from datetime import date

from werkzeug.security import generate_password_hash

from .. import chores as rules
from .. import avatars, ics, models, photos, themes, version, weather
from ..db import get_db
from ..auth import PIN_RE, PIN_RULE, require_pin
from ..clock import today
from ..colors import closest_conflict, normalize_hex, suggest_color, text_color_for

bp = Blueprint("admin", __name__, url_prefix="/admin")

MAX_NAME_LEN = 40


@bp.app_template_filter("birthday")
def birthday_label(iso_date):
    """'2014-03-04' -> 'Mar 4, 2014'."""
    try:
        born = date.fromisoformat(iso_date)
    except (TypeError, ValueError):
        return ""
    return f"{born:%b} {born.day}, {born.year}"


@bp.app_template_filter("ago")
def ago(iso_timestamp):
    """'just now', '5 min ago', '3 h ago', 'Dec 2'."""
    from datetime import datetime
    try:
        then = datetime.fromisoformat(iso_timestamp)
    except (TypeError, ValueError):
        return "never"
    seconds = (datetime.now() - then).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return then.strftime("%b ") + str(then.day)


@bp.route("/")
@require_pin
def index():
    return render_template("admin/index.html", member_count=len(models.list_members()),
                           chore_count=len(models.list_chores()),
                           calendars=models.list_calendars(),
                           weather=weather.status(get_db()),
                           albums=photos.list_albums(get_db()),
                           version=current_app.config["VERSION"],
                           last_update=version.last_update(current_app.config["DATA_DIR"]))


# --- Members ---------------------------------------------------------------

def _min_distance():
    return current_app.config["SETTINGS"]["color_min_distance"]


def _validate_member(name, color, exclude_id=None):
    """Return (clean_name, clean_color, error message or None)."""
    name = " ".join((name or "").split())
    color = normalize_hex(color)
    if not name:
        return name, color, "Name is required."
    if len(name) > MAX_NAME_LEN:
        return name, color, f"Name must be {MAX_NAME_LEN} characters or fewer."
    if models.member_name_taken(name, exclude_id):
        return name, color, f"There's already a member named {name}."
    if color is None:
        return name, color, "Pick a color."
    conflict = closest_conflict(color, models.color_owners(exclude_member=exclude_id), _min_distance())
    if conflict:
        return name, color, f"That color is too close to {conflict[0]}'s. Pick a more different color."
    return name, color, None


def _validate_birthday(value):
    """Optional birthday from the form -> (ISO date or None, error message or None)."""
    value = (value or "").strip()
    if not value:
        return None, None
    try:
        born = date.fromisoformat(value)
    except ValueError:
        return None, "That birthday isn't a valid date."
    if born > today():
        return None, "That birthday is in the future."
    return born.isoformat(), None


def _member_form():
    """Validated (name, color, birthday, error) from the posted member form."""
    birthday, error = _validate_birthday(request.form.get("birthday"))
    name, color, name_error = _validate_member(request.form.get("name"), request.form.get("color"),
                                               exclude_id=request.view_args.get("member_id"))
    return name, color, birthday, name_error or error


def _others_json(exclude_member=None, exclude_shared=False):
    return [{"name": label, "color": color}
            for label, color in models.color_owners(exclude_member, exclude_shared)]


@bp.route("/members", methods=["GET", "POST"])
@require_pin
def members():
    form = {"name": "", "color": None, "birthday": ""}
    if request.method == "POST":
        name, color, birthday, error = _member_form()
        if error:
            flash(error, "error")
            form = {"name": name, "color": color, "birthday": request.form.get("birthday", "")}
        else:
            models.create_member(name, color, birthday)
            flash(f"Added {name}.", "ok")
            return redirect(url_for("admin.members"))

    member_list = models.list_members()
    if form["color"] is None:
        form["color"] = suggest_color([c for _, c in models.color_owners()])
    return render_template(
        "admin/members.html",
        members=member_list,
        form=form,
        others=_others_json(),
        shared_color=models.shared_color(),
        shared_others=_others_json(exclude_shared=True),
        min_distance=_min_distance(),
    )


@bp.route("/members/shared", methods=["POST"])
@require_pin
def shared_color():
    """The one color for shared calendars, shared chores and vacations."""
    color = normalize_hex(request.form.get("color"))
    conflict = color and closest_conflict(color, models.color_owners(exclude_shared=True), _min_distance())
    if color is None:
        flash("Pick a color.", "error")
    elif conflict:
        flash(f"That color is too close to {conflict[0]}'s. Pick a more different color.", "error")
    else:
        models.set_shared_color(color)
        flash("Saved the shared color.", "ok")
    return redirect(url_for("admin.members"))


@bp.route("/members/<int:member_id>/edit", methods=["GET", "POST"])
@require_pin
def edit_member(member_id):
    member = models.get_member(member_id) or abort(404)
    form = {"name": member["name"], "color": member["color"], "birthday": member["birthday"] or ""}
    if request.method == "POST":
        name, color, birthday, error = _member_form()
        if error:
            flash(error, "error")
            form = {"name": name, "color": color or member["color"],
                    "birthday": request.form.get("birthday", "")}
        else:
            models.update_member(member_id, name, color, birthday)
            flash(f"Saved {name}.", "ok")
            return redirect(url_for("admin.members"))
    return render_template(
        "admin/member_edit.html",
        member=member,
        form=form,
        others=_others_json(exclude_member=member_id),
        min_distance=_min_distance(),
        text=text_color_for(member["color"]),
        picture_types=avatars.ACCEPT,
    )


@bp.route("/members/<int:member_id>/picture", methods=["POST"])
@require_pin
def member_picture(member_id):
    """Set or remove a member's picture. They can do it themselves on the chores page."""
    member = models.get_member(member_id) or abort(404)
    file = request.files.get("picture")
    if "remove" in request.form:
        models.set_avatar(member_id, None)
        flash(f"Removed {member['name']}'s picture.", "ok")
    elif not file or not file.filename:
        flash("Choose a picture first.", "error")
    else:
        try:
            models.set_avatar(member_id, avatars.make_avatar(file.stream))
            flash(f"Saved {member['name']}'s picture.", "ok")
        except avatars.AvatarError as exc:
            flash(str(exc), "error")
    return redirect(url_for("admin.edit_member", member_id=member_id))


@bp.route("/members/<int:member_id>/pin", methods=["POST"])
@require_pin
def member_pin(member_id):
    """Set or remove a member's own PIN. Either way their phones are signed out."""
    member = models.get_member(member_id) or abort(404)
    pin = request.form.get("pin", "")
    if "remove" in request.form:
        models.set_member_pin(member_id, None)
        flash(f"Removed {member['name']}'s PIN. They'll choose a new one on the chores page.", "ok")
    elif not PIN_RE.match(pin):
        flash(PIN_RULE, "error")
    else:
        models.set_member_pin(member_id, generate_password_hash(pin))
        flash(f"Set {member['name']}'s PIN.", "ok")
    return redirect(url_for("admin.edit_member", member_id=member_id))


@bp.route("/members/<int:member_id>/admin", methods=["POST"])
@require_pin
def member_admin(member_id):
    """Make the member an admin, or not (see auth.is_admin)."""
    member = models.get_member(member_id) or abort(404)
    on = "on" in request.form
    if not models.set_member_admin(member_id, on):
        flash(f"Set a PIN for {member['name']} first.", "error")
    else:
        flash(f"{member['name']} is {'now' if on else 'no longer'} an admin.", "ok")
    return redirect(url_for("admin.edit_member", member_id=member_id))


@bp.route("/members/<int:member_id>/move", methods=["POST"])
@require_pin
def move_member(member_id):
    direction = -1 if request.form.get("direction") == "up" else 1
    models.move_member(member_id, direction)
    return redirect(url_for("admin.members"))


@bp.route("/members/<int:member_id>/delete", methods=["GET", "POST"])
@require_pin
def delete_member(member_id):
    member = models.get_member(member_id) or abort(404)
    if request.method == "POST":
        models.delete_member(member_id, today())
        flash(f"Deleted {member['name']}.", "ok")
        return redirect(url_for("admin.members"))
    return render_template(
        "admin/member_delete.html",
        member=member,
        impact=models.member_delete_impact(member_id),
    )


# --- Chores ----------------------------------------------------------------

MAX_CHORE_LEN = 60


def _parse_chore_form(kind):
    """Validate the chore form. Returns (values dict, error message or None)."""
    f = request.form
    valid_ids = {m["id"] for m in models.list_members()}
    member_ids = []
    for raw in f.getlist("assignees"):  # arrives in on-screen order = rotation order
        if raw.isdigit() and int(raw) in valid_ids and int(raw) not in member_ids:
            member_ids.append(int(raw))

    values = {
        "kind": kind,
        "name": " ".join(f.get("name", "").split()),
        "member_ids": member_ids,
        "weekdays": rules.parse_weekdays(",".join(f.getlist("weekdays"))),
        "next_up": int(f["next_up"]) if f.get("next_up", "").isdigit() else None,
        "dates": [],
    }
    bad_date = False
    for raw in f.getlist("dates"):
        if not raw.strip():
            continue
        try:
            values["dates"].append(date.fromisoformat(raw.strip()))
        except ValueError:
            bad_date = True

    if not values["name"]:
        return values, "Chore name is required."
    if len(values["name"]) > MAX_CHORE_LEN:
        return values, f"Chore name must be {MAX_CHORE_LEN} characters or fewer."
    if not member_ids:
        return values, "Pick at least one person."
    if kind == "rotating":
        if not values["weekdays"]:
            return values, "Pick at least one day of the week."
        if values["next_up"] not in member_ids:
            values["next_up"] = member_ids[0]
    else:
        if bad_date:
            return values, "One of the dates isn't valid."
        if not values["dates"]:
            return values, "Pick a date."
    return values, None


def _empty_chore_form():
    return {"kind": "rotating", "name": "", "member_ids": [], "weekdays": [],
            "next_up": None, "dates": [today()]}


def _chore_form_context(values, editing=None):
    members = models.list_members()
    by_id = {m["id"]: m for m in members}
    # Checked people first, in their chosen order; then everyone else.
    ordered = [by_id[i] for i in values["member_ids"] if i in by_id]
    ordered += [m for m in members if m["id"] not in values["member_ids"]]
    return {
        "form": values,
        "picker_members": ordered,
        "weekday_names": rules.WEEKDAY_NAMES,
        "editing": editing,
        "has_members": bool(members),
    }


@bp.route("/stats")
@require_pin
def stats():
    # Yesterday's missed chores are otherwise saved at 3 am, and never on a dev machine.
    models.record_chore_history(today())
    return render_template("admin/stats.html", on_display=models.stats_on_display(),
                           **models.chore_stats(today()))


@bp.route("/stats/display", methods=["POST"])
@require_pin
def stats_display():
    on = "on" in request.form
    models.set_stats_on_display(on)
    flash("Chore stats are on the display." if on else "Chore stats are off the display.", "ok")
    return redirect(url_for("admin.stats"))


@bp.route("/stats/display/<int:member_id>", methods=["POST"])
@require_pin
def stats_display_member(member_id):
    """Include the member in the stats on the display, or leave them out."""
    member = models.get_member(member_id) or abort(404)
    on = "on" in request.form
    models.set_member_stats_on_display(member_id, on)
    flash(f"{member['name']}'s stats are {'on' if on else 'off'} the display.", "ok")
    return redirect(url_for("admin.stats"))


@bp.route("/chores", methods=["GET", "POST"])
@require_pin
def chores():
    values = _empty_chore_form()
    if request.method == "POST":
        kind = "dated" if request.form.get("kind") == "dated" else "rotating"
        values, error = _parse_chore_form(kind)
        if error:
            flash(error, "error")
        elif kind == "rotating":
            models.create_rotating_chore(values["name"], values["member_ids"],
                                         values["weekdays"], values["next_up"], today())
            flash(f"Added {values['name']}.", "ok")
            return redirect(url_for("admin.chores"))
        else:
            ids = models.create_dated_chores(values["name"], values["member_ids"], values["dates"])
            flash(f"Added {values['name']} on {len(ids)} date{'s' if len(ids) != 1 else ''}.", "ok")
            return redirect(url_for("admin.chores"))

    now = today()
    all_chores = models.list_chores()
    rotating = []
    for c in (c for c in all_chores if c["cyclical"]):
        person, day = models.chore_next_up(c, now)
        c["next_person"], c["next_date"] = person, day
        c["schedule"] = rules.describe_weekdays(c["weekdays"])
        c["upcoming"] = models.chore_upcoming(c, now, 4)
        rotating.append(c)
    dated = [c for c in all_chores if not c["cyclical"]]
    upcoming_dated = sorted((c for c in dated if c["date"] >= now), key=lambda c: (c["date"], c["name"]))
    past_dated = sorted((c for c in dated if c["date"] < now), key=lambda c: c["date"], reverse=True)

    return render_template(
        "admin/chores.html",
        rotating=rotating,
        upcoming_dated=upcoming_dated,
        past_dated=past_dated,
        today=now,
        text_color_for=text_color_for,
        **_chore_form_context(values),
    )


@bp.route("/chores/<int:chore_id>/edit", methods=["GET", "POST"])
@require_pin
def edit_chore(chore_id):
    chore = models.get_chore(chore_id) or abort(404)
    kind = "rotating" if chore["cyclical"] else "dated"
    now = today()
    if request.method == "POST":
        values, error = _parse_chore_form(kind)
        if kind == "dated" and len(values["dates"]) > 1:
            error = error or "A specific-date chore has one date. Add a new chore for other dates."
        if error:
            flash(error, "error")
        else:
            if kind == "rotating":
                models.update_rotating_chore(chore_id, values["name"], values["member_ids"],
                                             values["weekdays"], values["next_up"], now)
            else:
                models.update_dated_chore(chore_id, values["name"], values["member_ids"],
                                          values["dates"][0])
            flash(f"Saved {values['name']}.", "ok")
            return redirect(url_for("admin.chores"))
    else:
        next_person, _ = models.chore_next_up(chore, now) if chore["cyclical"] else (None, None)
        values = {
            "kind": kind,
            "name": chore["name"],
            "member_ids": [m["id"] for m in chore["assignees"]],
            "weekdays": chore["weekdays"],
            "next_up": next_person["id"] if next_person else None,
            "dates": [chore["date"]] if chore["date"] else [],
        }
    return render_template("admin/chore_edit.html", chore=chore,
                           **_chore_form_context(values, editing=chore))


@bp.route("/chores/<int:chore_id>/delete", methods=["POST"])
@require_pin
def delete_chore(chore_id):
    chore = models.get_chore(chore_id) or abort(404)
    models.delete_chore(chore_id)
    flash(f"Deleted {chore['name']}.", "ok")
    return redirect(url_for("admin.chores"))


# --- Calendars ---------------------------------------------------------------

def _parse_calendar_form():
    """Returns (values, error). values: name, url, member_id (None = shared), enabled."""
    f = request.form
    owner = f.get("owner", "")
    values = {
        "name": " ".join(f.get("name", "").split()),
        "url": ics.normalize_url(f.get("url", "")),
        "raw_url": f.get("url", "").strip(),
        "member_id": int(owner) if owner.isdigit() else None,
        "shared": owner == "shared",
        # Edit form sends a hidden "0" plus the checkbox's "1" when ticked; add form sends neither.
        "enabled": "1" in f.getlist("enabled") if "enabled" in f else True,
    }
    if not values["name"]:
        return values, "Calendar name is required."
    if len(values["name"]) > MAX_NAME_LEN:
        return values, f"Calendar name must be {MAX_NAME_LEN} characters or fewer."
    if values["url"] is None:
        return values, "Paste a calendar link starting with https:// or webcal://."
    if not values["shared"] and (values["member_id"] is None or models.get_member(values["member_id"]) is None):
        return values, "Choose who the calendar is for."
    return values, None


def _refresh_one(calendar_id):
    cal = models.get_calendar(calendar_id)
    return ics.refresh_calendar(get_db(), calendar_id, cal["url"], today())


def _calendar_form_context(form):
    return {
        "form": form,
        "members": models.list_members(),
        "display_url": ics.display_url,
        "shared_color": models.shared_color(),
    }


@bp.route("/calendars", methods=["GET", "POST"])
@require_pin
def calendars():
    form = None
    if request.method == "POST":
        values, error = _parse_calendar_form()
        if error:
            flash(error, "error")
            form = values
        else:
            cid = models.create_calendar(values["name"], values["url"],
                                         None if values["shared"] else values["member_id"])
            count, fetch_error = _refresh_one(cid)
            if fetch_error:
                flash(f"Added {values['name']}, but it couldn't be loaded yet: {fetch_error}", "error")
            else:
                flash(f"Added {values['name']} ({count} events).", "ok")
            return redirect(url_for("admin.calendars"))
    return _calendars_page(form)


def _calendars_page(form=None, vacation_form=None):
    if form is None:
        form = {"name": "", "raw_url": "", "member_id": None, "shared": False, "enabled": True}
    now = today()
    vacations = models.list_vacations()
    return render_template(
        "admin/calendars.html", calendars=models.list_calendars(),
        vacations=[v for v in vacations if v["end_date"] >= now],
        past_vacations=sorted((v for v in vacations if v["end_date"] < now),
                              key=lambda v: v["start_date"], reverse=True),
        vacation_form=vacation_form or {"name": "", "start_date": now, "end_date": now},
        today=now, **_calendar_form_context(form))


# --- Vacations (on the Calendars page) ----------------------------------------------

def _parse_vacation_form():
    """Returns (values, error). Rules about the past are checked by the models."""
    f = request.form
    values = {"name": " ".join(f.get("name", "").split())}
    error = None
    for key in ("start_date", "end_date"):
        try:
            values[key] = date.fromisoformat(f.get(key, "").strip())
        except ValueError:
            values[key] = None
            error = error or "Pick a first and last day."
    if not values["name"]:
        error = "Give the vacation a name."
    elif len(values["name"]) > MAX_NAME_LEN:
        error = f"The name must be {MAX_NAME_LEN} characters or fewer."
    return values, error


@bp.route("/vacations", methods=["POST"])
@require_pin
def add_vacation():
    values, error = _parse_vacation_form()
    if not error:
        try:
            models.create_vacation(values["name"], values["start_date"], values["end_date"], today())
        except models.VacationError as exc:
            error = str(exc)
    if error:
        flash(error, "error")
        return _calendars_page(vacation_form=values)
    flash(f"Added the vacation {values['name']}.", "ok")
    return redirect(url_for("admin.calendars"))


@bp.route("/vacations/<int:vacation_id>/edit", methods=["GET", "POST"])
@require_pin
def edit_vacation(vacation_id):
    vacation = models.get_vacation(vacation_id) or abort(404)
    now = today()
    if vacation["end_date"] < now:
        flash("That vacation is over and can't be changed.", "error")
        return redirect(url_for("admin.calendars"))
    form = vacation
    if request.method == "POST":
        form, error = _parse_vacation_form()
        if models.vacation_started(vacation, now):
            form["start_date"] = vacation["start_date"]   # fixed; the field is read-only
        if not error:
            try:
                models.update_vacation(vacation_id, form["name"], form["start_date"], form["end_date"], now)
            except models.VacationError as exc:
                error = str(exc)
        if not error:
            flash(f"Saved {form['name']}.", "ok")
            return redirect(url_for("admin.calendars"))
        flash(error, "error")
    return render_template("admin/vacation_edit.html", vacation=vacation, vacation_form=form,
                           started=models.vacation_started(vacation, now), today=now)


@bp.route("/vacations/<int:vacation_id>/end", methods=["POST"])
@require_pin
def end_vacation(vacation_id):
    vacation = models.get_vacation(vacation_id) or abort(404)
    try:
        models.end_vacation_today(vacation_id, today())
        flash(f"{vacation['name']} ends today. The screen comes on at noon.", "ok")
    except models.VacationError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.calendars"))


@bp.route("/vacations/<int:vacation_id>/delete", methods=["POST"])
@require_pin
def delete_vacation(vacation_id):
    vacation = models.get_vacation(vacation_id) or abort(404)
    try:
        models.delete_vacation(vacation_id, today())
        flash(f"Deleted the vacation {vacation['name']}.", "ok")
    except models.VacationError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.calendars"))


@bp.route("/calendars/<int:calendar_id>/edit", methods=["GET", "POST"])
@require_pin
def edit_calendar(calendar_id):
    cal = models.get_calendar(calendar_id) or abort(404)
    form = {"name": cal["name"], "raw_url": cal["url"], "member_id": cal["member_id"],
            "shared": cal["member_id"] is None, "enabled": bool(cal["enabled"])}
    if request.method == "POST":
        values, error = _parse_calendar_form()
        if error:
            flash(error, "error")
            form = values
        else:
            models.update_calendar(calendar_id, values["name"], values["url"],
                                   None if values["shared"] else values["member_id"],
                                   values["enabled"])
            if values["url"] != cal["url"] and values["enabled"]:
                _refresh_one(calendar_id)
            flash(f"Saved {values['name']}.", "ok")
            return redirect(url_for("admin.calendars"))
    return render_template("admin/calendar_edit.html", calendar=cal,
                           **_calendar_form_context(form))


@bp.route("/calendars/<int:calendar_id>/refresh", methods=["POST"])
@require_pin
def refresh_calendar(calendar_id):
    cal = models.get_calendar(calendar_id) or abort(404)
    count, error = _refresh_one(calendar_id)
    if error:
        flash(f"{cal['name']}: {error}", "error")
    else:
        flash(f"Refreshed {cal['name']} ({count} events).", "ok")
    return redirect(url_for("admin.calendars"))


@bp.route("/calendars/refresh", methods=["POST"])
@require_pin
def refresh_all_calendars():
    results = ics.refresh_all(get_db(), today())
    failed = [cid for cid, err in results.items() if err]
    if failed:
        flash(f"Refreshed {len(results) - len(failed)} of {len(results)}. See errors below.", "error")
    else:
        flash(f"Refreshed {len(results)} calendar{'s' if len(results) != 1 else ''}.", "ok")
    return redirect(url_for("admin.calendars"))


@bp.route("/calendars/<int:calendar_id>/delete", methods=["POST"])
@require_pin
def delete_calendar(calendar_id):
    cal = models.get_calendar(calendar_id) or abort(404)
    models.delete_calendar(calendar_id)
    flash(f"Deleted {cal['name']}.", "ok")
    return redirect(url_for("admin.calendars"))


@bp.route("/calendars/test", methods=["POST"])
@require_pin
def test_calendar():
    """Try a feed link without saving it. Returns JSON for the Test button."""
    url = ics.normalize_url(request.form.get("url", ""))
    if url is None:
        return jsonify(ok=False, error="Paste a calendar link starting with https:// or webcal://.")
    try:
        start, end = ics.fetch_window(today())
        events = ics.parse_events(ics.fetch(url), start, end)
    except ics.FetchError as exc:
        return jsonify(ok=False, error=str(exc))
    now = today().isoformat()
    upcoming = [e for e in events if e["end"] >= now][:5]
    return jsonify(ok=True, count=len(events),
                   upcoming=[{"start": e["start"], "summary": e["summary"], "all_day": e["all_day"]}
                             for e in upcoming])


# --- Weather -----------------------------------------------------------------

def _units():
    return current_app.config["SETTINGS"]["weather_units"]


@bp.route("/weather", methods=["GET", "POST"])
@require_pin
def weather_page():
    db = get_db()
    if request.method == "POST":
        try:
            name = " ".join(request.form.get("name", "").split())[:80] or "Custom location"
            lat = float(request.form["latitude"])
            lon = float(request.form["longitude"])
            weather.set_location(db, name, round(lat, 4), round(lon, 4))
        except (KeyError, ValueError) as exc:
            flash(str(exc) if "Latitude" in str(exc) else "Enter a valid latitude and longitude.", "error")
            return redirect(url_for("admin.weather_page"))
        error = weather.refresh(db, _units())
        if error:
            flash(f"Saved {name}, but the weather couldn't be loaded yet: {error}", "error")
        else:
            flash(f"Weather location set to {name}.", "ok")
        return redirect(url_for("admin.weather_page"))

    query = request.args.get("q", "").strip()
    results, search_error = [], None
    if query:
        try:
            results = weather.search_places(query)
        except weather.WeatherError as exc:
            search_error = str(exc)
    return render_template("admin/weather.html", status=weather.status(db), query=query,
                           results=results, search_error=search_error, units=_units())


@bp.route("/weather/refresh", methods=["POST"])
@require_pin
def weather_refresh():
    error = weather.refresh(get_db(), _units())
    flash(f"Weather: {error}" if error else "Weather updated.", "error" if error else "ok")
    return redirect(url_for("admin.weather_page"))


@bp.route("/weather/clear", methods=["POST"])
@require_pin
def weather_clear():
    weather.clear_location(get_db())
    flash("Weather location removed. The widget is hidden.", "ok")
    return redirect(url_for("admin.weather_page"))


# --- Photos ------------------------------------------------------------------

def _photo_root():
    return photos.photo_root(current_app.config["DATA_DIR"])


def _parse_album_form():
    """Returns (values, error). values: name, url, raw_url, provider, enabled."""
    f = request.form
    values = {
        "name": " ".join(f.get("name", "").split()),
        "raw_url": f.get("url", "").strip(),
        "url": None, "provider": None,
        "enabled": "1" in f.getlist("enabled") if "enabled" in f else True,
    }
    try:
        values["provider"], values["url"] = photos.detect(values["raw_url"])
    except photos.AlbumError as exc:
        return values, str(exc)
    if not values["name"]:
        return values, "Album name is required."
    if len(values["name"]) > MAX_NAME_LEN:
        return values, f"Album name must be {MAX_NAME_LEN} characters or fewer."
    return values, None


def _sync_album_now(album_id):
    """Read the album's photo list (fast: no photos are downloaded until shown)."""
    return photos.sync_album(get_db(), album_id, _photo_root())


def _sync_message(name, result):
    if result["error"]:
        return f"{name}: {result['error']}", "error"
    parts = [f"{result['added']} new photo{'s' if result['added'] != 1 else ''}"]
    if result["removed"]:
        parts.append(f"{result['removed']} removed")
    return f"{name}: {', '.join(parts)}.", "ok"


def _photos_page(form, status=200):
    db = get_db()
    return render_template("admin/photos.html", albums=photos.list_albums(db), form=form,
                           interval=photos.get_interval_minutes(db), display_url=photos.display_url,
                           min_interval=photos.MIN_INTERVAL_MINUTES, cache_size=photos.CACHE_SIZE,
                           max_interval=photos.MAX_INTERVAL_MINUTES), status


@bp.route("/photos", methods=["GET", "POST"])
@require_pin
def photos_page():
    form = {"name": "", "raw_url": "", "enabled": True}
    if request.method == "POST":
        values, error = _parse_album_form()
        if error:
            flash(error, "error")
            return _photos_page(values)
        album_id = photos.create_album(get_db(), values["name"], values["url"], values["provider"])
        msg, category = _sync_message(f"Added {values['name']}", _sync_album_now(album_id))
        flash(msg, category)
        return redirect(url_for("admin.photos_page"))
    return _photos_page(form)


@bp.route("/photos/interval", methods=["POST"])
@require_pin
def photo_interval():
    try:
        minutes = int(request.form.get("minutes", ""))
        photos.set_interval_minutes(get_db(), minutes)
    except ValueError as exc:
        flash(str(exc) if "Choose" in str(exc) else "Enter a whole number of minutes.", "error")
    else:
        flash(f"Photos now change every {minutes} minute{'s' if minutes != 1 else ''}.", "ok")
    return redirect(url_for("admin.photos_page"))


@bp.route("/photos/<int:album_id>/edit", methods=["GET", "POST"])
@require_pin
def edit_album(album_id):
    db = get_db()
    album = photos.get_album(db, album_id) or abort(404)
    form = {"name": album["name"], "raw_url": album["url"], "enabled": bool(album["enabled"])}
    if request.method == "POST":
        values, error = _parse_album_form()
        if error:
            flash(error, "error")
            form = values
        else:
            photos.update_album(db, album_id, values["name"], values["url"], values["provider"],
                                values["enabled"], _photo_root())
            if values["url"] != album["url"] and values["enabled"]:
                msg, category = _sync_message(f"Saved {values['name']}", _sync_album_now(album_id))
                flash(msg, category)
            else:
                flash(f"Saved {values['name']}.", "ok")
            return redirect(url_for("admin.photos_page"))
    return render_template("admin/album_edit.html", album=album, form=form)


@bp.route("/photos/<int:album_id>/refresh", methods=["POST"])
@require_pin
def refresh_album(album_id):
    album = photos.get_album(get_db(), album_id) or abort(404)
    msg, category = _sync_message(album["name"], _sync_album_now(album_id))
    flash(msg, category)
    return redirect(url_for("admin.photos_page"))


@bp.route("/photos/<int:album_id>/delete", methods=["POST"])
@require_pin
def delete_album(album_id):
    album = photos.get_album(get_db(), album_id) or abort(404)
    photos.delete_album(get_db(), album_id, _photo_root())
    flash(f"Deleted {album['name']}.", "ok")
    return redirect(url_for("admin.photos_page"))


@bp.route("/photos/test", methods=["POST"])
@require_pin
def test_album():
    """Read an album link without saving or downloading. JSON for the Test button."""
    try:
        provider, url = photos.detect(request.form.get("url", ""))
        listing = photos.list_album(provider, url)
    except photos.AlbumError as exc:
        return jsonify(ok=False, error=str(exc))
    return jsonify(ok=True, provider=provider, title=listing["title"], count=len(listing["items"]),
                   skipped_videos=listing["skipped_videos"], capped=len(listing["items"]) > photos.MAX_PHOTOS,
                   max_photos=photos.MAX_PHOTOS)


# --- Theme -------------------------------------------------------------------

THEME_MONTHS = 12


def _parse_month(ym):
    try:
        year, month = (int(x) for x in ym.split("-"))
        date(year, month, 1)
    except ValueError:
        abort(404)
    return year, month


@bp.route("/theme")
@require_pin
def theme_page():
    settings = themes.load(get_db())
    presets = {key: themes.preset(key) for key in themes.PRESETS}
    return render_template("admin/theme.html", settings=settings, presets=presets,
                           plan=themes.month_plan(today(), THEME_MONTHS, settings),
                           today_theme=themes.theme_for_day(today(), settings))


@bp.route("/theme/options", methods=["POST"])
@require_pin
def theme_options():
    themes.set_options(get_db(), "off" if request.form.get("mode") == "off" else "auto",
                       "1" in request.form.getlist("holiday_days"))
    flash("Theme settings saved.", "ok")
    return redirect(url_for("admin.theme_page"))


@bp.route("/theme/month/<ym>", methods=["POST"])
@require_pin
def theme_month(ym):
    year, month = _parse_month(ym)
    try:
        themes.set_month(get_db(), year, month, request.form.get("preset", ""),
                         {f: request.form.get(f) for f in themes.COLOR_FIELDS})
    except ValueError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Saved the theme for {date(year, month, 1).strftime('%B %Y')}.", "ok")
    return redirect(url_for("admin.theme_page") + f"#m-{ym}")


@bp.route("/theme/month/<ym>/reset", methods=["POST"])
@require_pin
def theme_month_reset(ym):
    year, month = _parse_month(ym)
    themes.reset_month(get_db(), year, month)
    flash(f"{date(year, month, 1).strftime('%B %Y')} is back to its automatic theme.", "ok")
    return redirect(url_for("admin.theme_page") + f"#m-{ym}")
