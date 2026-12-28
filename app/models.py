"""Data access helpers."""

import secrets
from datetime import date, datetime, timedelta

from . import chores as rules
from .db import get_db


def get_setting(key, default=None):
    row = get_db().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    db = get_db()
    db.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    db.commit()


# --- Members ---------------------------------------------------------------

def list_members():
    return get_db().execute(
        "SELECT * FROM members ORDER BY sort_order, name COLLATE NOCASE"
    ).fetchall()


def get_member(member_id):
    return get_db().execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()


def member_name_taken(name, exclude_id=None):
    row = get_db().execute(
        "SELECT 1 FROM members WHERE name = ? COLLATE NOCASE AND id IS NOT ?",
        (name, exclude_id),
    ).fetchone()
    return row is not None


def create_member(name, color, birthday=None):
    db = get_db()
    next_order = db.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 FROM members").fetchone()[0]
    cur = db.execute(
        "INSERT INTO members (name, color, sort_order, birthday) VALUES (?, ?, ?, ?)",
        (name, color, next_order, birthday),
    )
    db.commit()
    return cur.lastrowid


def update_member(member_id, name, color, birthday=None):
    db = get_db()
    db.execute("UPDATE members SET name = ?, color = ?, birthday = ? WHERE id = ?",
               (name, color, birthday, member_id))
    db.commit()


def set_member_pin(member_id, pin_hash):
    """The member's own PIN, already hashed. None removes it, and with it being
    an admin: anyone can choose a PIN for a member who has none."""
    db = get_db()
    db.execute("UPDATE members SET pin_hash = ?, is_admin = is_admin AND ? WHERE id = ?",
               (pin_hash, pin_hash is not None, member_id))
    db.commit()


def set_member_admin(member_id, on: bool) -> bool:
    """Make the member an admin, or not. False if they have no PIN."""
    db = get_db()
    cur = db.execute("UPDATE members SET is_admin = ? WHERE id = ? AND (pin_hash IS NOT NULL OR NOT ?)",
                     (on, member_id, on))
    db.commit()
    return cur.rowcount == 1


def set_avatar(member_id, image: bytes | None):
    """The member's picture, from avatars.make_avatar(). None removes it."""
    db = get_db()
    with db:
        if image is None:
            db.execute("DELETE FROM avatars WHERE member_id = ?", (member_id,))
        else:
            db.execute("INSERT OR REPLACE INTO avatars (member_id, image) VALUES (?, ?)", (member_id, image))
        db.execute("UPDATE members SET avatar = ? WHERE id = ?",
                   (secrets.token_hex(8) if image else None, member_id))


def get_avatar(member_id) -> bytes | None:
    row = get_db().execute("SELECT image FROM avatars WHERE member_id = ?", (member_id,)).fetchone()
    return row["image"] if row else None


def birthday_in(birthday: date, year: int) -> date:
    """The day a birthday falls on in `year`. Feb 29 birthdays are Feb 28 in other years."""
    try:
        return birthday.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


def birthdays_between(start: date, end: date):
    """[(member row, date)] for member birthdays in [start, end), in date order."""
    found = []
    for m in list_members():
        if not m["birthday"]:
            continue
        try:
            born = date.fromisoformat(m["birthday"])
        except ValueError:
            continue
        for year in range(start.year, end.year + 1):
            day = birthday_in(born, year)
            if start <= day < end:
                found.append((m, day))
    return sorted(found, key=lambda pair: (pair[1], pair[0]["sort_order"]))


def move_member(member_id, direction):
    """Swap a member with its neighbour. direction: -1 (up) or +1 (down)."""
    members = list_members()
    ids = [m["id"] for m in members]
    if member_id not in ids:
        return
    i = ids.index(member_id)
    j = i + direction
    if not 0 <= j < len(ids):
        return
    ids[i], ids[j] = ids[j], ids[i]
    db = get_db()
    db.executemany("UPDATE members SET sort_order = ? WHERE id = ?",
                   [(order, mid) for order, mid in enumerate(ids)])
    db.commit()


def member_delete_impact(member_id):
    """What deleting this member would change, for the confirmation page."""
    db = get_db()
    calendars = db.execute(
        "SELECT name FROM calendars WHERE member_id = ? ORDER BY name", (member_id,)
    ).fetchall()
    chores = db.execute(
        """
        SELECT c.name,
               (SELECT COUNT(*) FROM chore_assignees a2 WHERE a2.chore_id = c.id) AS assignee_count
        FROM chores c JOIN chore_assignees a ON a.chore_id = c.id
        WHERE a.member_id = ?
        ORDER BY c.name
        """,
        (member_id,),
    ).fetchall()
    return {
        "calendars": [r["name"] for r in calendars],
        "chores_deleted": [r["name"] for r in chores if r["assignee_count"] == 1],
        "chores_updated": [r["name"] for r in chores if r["assignee_count"] > 1],
    }


def delete_member(member_id, today: date):
    """Delete a member, their calendars, their chore assignments, and chores left with nobody.

    Rotating chores they were in are re-anchored: if it was their turn next, the
    following person takes it; otherwise whoever was next stays next.
    """
    db = get_db()
    with db:
        affected = [r["chore_id"] for r in db.execute(
            "SELECT a.chore_id FROM chore_assignees a JOIN chores c ON c.id = a.chore_id "
            "WHERE a.member_id = ? AND c.cyclical = 1", (member_id,))]
        new_next = {}
        for chore_id in affected:
            chore = get_chore(chore_id)
            order = [m["id"] for m in chore["assignees"]]
            person, _ = _next_up_for(chore, order, today)
            if person == member_id:
                i = order.index(member_id)
                remaining_after = order[i + 1:] + order[:i]
                person = remaining_after[0] if remaining_after else None
            new_next[chore_id] = person

        # Calendars, events and chore_assignees go via ON DELETE CASCADE.
        db.execute("DELETE FROM members WHERE id = ?", (member_id,))
        db.execute("DELETE FROM chores WHERE id NOT IN (SELECT DISTINCT chore_id FROM chore_assignees)")

        for chore_id in {r["chore_id"] for r in db.execute("SELECT chore_id FROM chore_assignees")}:
            order = [r["member_id"] for r in db.execute(
                "SELECT member_id FROM chore_assignees WHERE chore_id = ? ORDER BY position",
                (chore_id,))]
            _set_assignees(chore_id, order)
            if chore_id in new_next:
                _reanchor(chore_id, order, new_next[chore_id], today)


# --- Chores ----------------------------------------------------------------

def _chore_dict(row):
    db = get_db()
    assignees = db.execute(
        "SELECT m.* FROM chore_assignees a JOIN members m ON m.id = a.member_id "
        "WHERE a.chore_id = ? ORDER BY a.position", (row["id"],)
    ).fetchall()
    chore = dict(row)
    chore["cyclical"] = bool(row["cyclical"])
    chore["weekdays"] = rules.parse_weekdays(row["weekdays"])
    chore["start_date"] = date.fromisoformat(row["start_date"]) if row["start_date"] else None
    chore["date"] = date.fromisoformat(row["date"]) if row["date"] else None
    chore["assignees"] = [dict(m) for m in assignees]
    return chore


def get_chore(chore_id):
    row = get_db().execute("SELECT * FROM chores WHERE id = ?", (chore_id,)).fetchone()
    return _chore_dict(row) if row else None


def list_chores():
    rows = get_db().execute("SELECT * FROM chores ORDER BY name COLLATE NOCASE, date").fetchall()
    return [_chore_dict(r) for r in rows]


def _next_up_for(chore, order, today):
    """(member id, date) next up for a rotating chore given its assignee id order."""
    return rules.next_up(chore["start_date"], chore["rotation_offset"],
                         chore["weekdays"], order, today, vacation_days())


def chore_next_up(chore, today):
    """(member dict, date) next up for a rotating chore."""
    return rules.next_up(chore["start_date"], chore["rotation_offset"],
                         chore["weekdays"], chore["assignees"], today, vacation_days())


def chore_upcoming(chore, today, count):
    """The next `count` (date, member dict) turns of a rotating chore, vacations skipped."""
    return rules.upcoming(chore["start_date"], chore["rotation_offset"], chore["weekdays"],
                          chore["assignees"], today, count, vacation_days())


def _set_assignees(chore_id, member_ids):
    db = get_db()
    db.execute("DELETE FROM chore_assignees WHERE chore_id = ?", (chore_id,))
    db.executemany(
        "INSERT INTO chore_assignees (chore_id, member_id, position) VALUES (?, ?, ?)",
        [(chore_id, mid, pos) for pos, mid in enumerate(member_ids)],
    )


def _reanchor(chore_id, member_ids, next_up_id, today):
    offset = member_ids.index(next_up_id) if next_up_id in member_ids else 0
    get_db().execute(
        "UPDATE chores SET start_date = ?, rotation_offset = ? WHERE id = ?",
        (today.isoformat(), offset, chore_id),
    )


def create_rotating_chore(name, member_ids, weekdays, next_up_id, today):
    db = get_db()
    with db:
        cur = db.execute(
            "INSERT INTO chores (name, cyclical, weekdays) VALUES (?, 1, ?)",
            (name, rules.format_weekdays_csv(weekdays)),
        )
        _set_assignees(cur.lastrowid, member_ids)
        _reanchor(cur.lastrowid, member_ids, next_up_id, today)
    return cur.lastrowid


def update_rotating_chore(chore_id, name, member_ids, weekdays, next_up_id, today):
    db = get_db()
    with db:
        db.execute("UPDATE chores SET name = ?, weekdays = ? WHERE id = ?",
                   (name, rules.format_weekdays_csv(weekdays), chore_id))
        _set_assignees(chore_id, member_ids)
        _reanchor(chore_id, member_ids, next_up_id, today)


def create_dated_chores(name, member_ids, dates):
    """One separate chore per date. Returns the new ids."""
    db = get_db()
    ids = []
    with db:
        for day in sorted(set(dates)):
            cur = db.execute("INSERT INTO chores (name, cyclical, date) VALUES (?, 0, ?)",
                             (name, day.isoformat()))
            _set_assignees(cur.lastrowid, member_ids)
            ids.append(cur.lastrowid)
    return ids


def update_dated_chore(chore_id, name, member_ids, day):
    db = get_db()
    with db:
        db.execute("UPDATE chores SET name = ?, date = ? WHERE id = ?",
                   (name, day.isoformat(), chore_id))
        _set_assignees(chore_id, member_ids)


def delete_chore(chore_id):
    db = get_db()
    with db:
        db.execute("DELETE FROM chores WHERE id = ?", (chore_id,))


def chores_for_day(day: date):
    """Bars to show on `day`: [{"id", "chore": name, "members": [member dict]}], by chore name.

    Rotating chores list their one person; specific-date chores everyone assigned.
    Each member has a "done" flag: whether they've checked the chore off for that day.
    Nothing on a vacation day.
    """
    skip = vacation_days()
    if day in skip:
        return []
    done = {(r["chore_id"], r["member_id"]) for r in get_db().execute(
        "SELECT chore_id, member_id FROM chore_history WHERE date = ? AND completed_at IS NOT NULL",
        (day.isoformat(),))}

    def bar(chore, members):
        return {"id": chore["id"], "chore": chore["name"],
                "members": [m | {"done": (chore["id"], m["id"]) in done} for m in members]}

    bars = []
    for chore in list_chores():
        if not chore["active"]:
            continue
        if chore["cyclical"]:
            person = rules.assignee_on(chore["start_date"], chore["rotation_offset"],
                                       chore["weekdays"], chore["assignees"], day, skip)
            if person:
                bars.append(bar(chore, [person]))
        elif chore["date"] == day and chore["assignees"]:
            bars.append(bar(chore, chore["assignees"]))
    return bars


def set_chore_done(chore_id, member_id, day: date, done: bool, now: datetime) -> bool:
    """Check a chore off (or uncheck it) for one person on one day.

    False if that person doesn't have that chore that day.
    """
    names = next(((b["chore"], m["name"]) for b in chores_for_day(day) if b["id"] == chore_id
                  for m in b["members"] if m["id"] == member_id), None)
    if names is None:
        return False
    db = get_db()
    with db:
        if done:
            db.execute("INSERT OR IGNORE INTO chore_history"
                       " (date, chore_id, member_id, chore_name, member_name, completed_at)"
                       " VALUES (?, ?, ?, ?, ?, ?)",
                       (day.isoformat(), chore_id, member_id, *names, now.isoformat()))
        else:
            db.execute("DELETE FROM chore_history WHERE date = ? AND chore_id = ? AND member_id = ?",
                       (day.isoformat(), chore_id, member_id))
    return True


def record_chore_history(today: date) -> int:
    """Add a "missed" row for every chore not checked off, up to yesterday. Returns how many.

    Runs nightly (deploy/update.sh). Each day is recorded once and existing rows are never
    changed, so later edits to chores don't rewrite the past. Skipped nights are caught up.
    """
    yesterday = today - timedelta(days=1)
    day = date.fromisoformat(get_setting("chore_history_through")) + timedelta(days=1)
    if day > yesterday:
        return 0
    db = get_db()
    added = 0
    with db:
        while day <= yesterday:
            iso = day.isoformat()
            # An older day without a single check: the Pi was probably off, so don't count it.
            if day == yesterday or db.execute(
                    "SELECT 1 FROM chore_history WHERE date = ?", (iso,)).fetchone():
                # Rotations created or edited after that day: who was due can't be known any more.
                unknown = {r["id"] for r in db.execute(
                    "SELECT id FROM chores WHERE cyclical = 1 AND start_date > ?", (iso,))}
                missed = [(iso, bar["id"], m["id"], bar["chore"], m["name"])
                          for bar in chores_for_day(day) if bar["id"] not in unknown
                          for m in bar["members"] if not m["done"]]
                db.executemany(
                    "INSERT OR IGNORE INTO chore_history (date, chore_id, member_id, chore_name, member_name)"
                    " VALUES (?, ?, ?, ?, ?)", missed)
                added += len(missed)
            day += timedelta(days=1)
        db.execute("UPDATE settings SET value = ? WHERE key = 'chore_history_through'",
                   (yesterday.isoformat(),))
    return added


RECENT_DAYS = 14   # the wall display's completion percentage


def chore_stats(today: date, months: int = 6):
    """Each member's streak and monthly success, from the chore history.

    {"months": [first of month, newest first],
     "members": [{"member": row, "streak": days, "recent_percent": last RECENT_DAYS days,
                  "months": [{"done", "assigned", "percent"}]}]}

    Only complete days count: from chore_history_start to yesterday. The percentage is rounded
    down, so 100 means nothing was missed; it's None for a time without chores. The streak is
    the days in a row with every chore done. Days without chores are passed over. Today counts
    once everything is done, and doesn't end the streak before that.
    """
    start = date.fromisoformat(get_setting("chore_history_start"))
    month, shown = today.replace(day=1), []
    while len(shown) < months and (not shown or month >= start.replace(day=1)):
        shown.append(month)
        month = (month - timedelta(days=1)).replace(day=1)

    db = get_db()
    window = (start.isoformat(), today.isoformat())
    counts = {(r["member_id"], r["month"]): (r["done"], r["assigned"]) for r in db.execute(
        "SELECT member_id, substr(date, 1, 7) AS month, COUNT(completed_at) AS done, COUNT(*) AS assigned"
        " FROM chore_history WHERE date >= ? AND date < ? GROUP BY member_id, month", window)}
    past_days = {}   # member id: [row per day with chores], newest day first
    for r in db.execute(
            "SELECT member_id, date, COUNT(completed_at) AS done, COUNT(*) AS assigned FROM chore_history"
            " WHERE date >= ? AND date < ? GROUP BY member_id, date ORDER BY date DESC", window):
        past_days.setdefault(r["member_id"], []).append(r)
    todays = {}
    for bar in chores_for_day(today):
        for m in bar["members"]:
            todays.setdefault(m["id"], []).append(m["done"])

    def percent(done, assigned):
        return done * 100 // assigned if assigned else None

    def month_stats(member_id, first):
        done, assigned = counts.get((member_id, f"{first:%Y-%m}"), (0, 0))
        return {"done": done, "assigned": assigned, "percent": percent(done, assigned)}

    def recent_percent(member_id):
        since = (today - timedelta(days=RECENT_DAYS)).isoformat()
        days = [r for r in past_days.get(member_id, []) if r["date"] >= since]
        return percent(sum(r["done"] for r in days), sum(r["assigned"] for r in days))

    def streak(member_id):
        perfect = [r["done"] == r["assigned"] for r in past_days.get(member_id, [])]
        past = perfect.index(False) if False in perfect else len(perfect)
        return past + (member_id in todays and all(todays[member_id]))

    return {"months": shown,
            "members": [{"member": m, "streak": streak(m["id"]),
                         "recent_percent": recent_percent(m["id"]),
                         "months": [month_stats(m["id"], first) for first in shown]}
                        for m in list_members()]}


def stats_on_display() -> bool:
    """Whether the wall display shows chore stats (switched on the admin Stats page)."""
    return get_setting("display_chore_stats") == "1"


def set_stats_on_display(on: bool):
    set_setting("display_chore_stats", "1" if on else "0")


def set_member_stats_on_display(member_id, on: bool):
    """Whether this member is among the stats on the wall display. Other pages show them either way."""
    db = get_db()
    db.execute("UPDATE members SET stats_on_display = ? WHERE id = ?", (on, member_id))
    db.commit()


def upcoming_dated_chores(today: date, days: int):
    """Specific-date chores due in the `days` days after `today` (today itself excluded).

    Same bars as chores_for_day plus "date", soonest first. Rotating chores are left out.
    """
    last = today + timedelta(days=days)
    skip = vacation_days()
    due = [c for c in list_chores()
           if c["active"] and not c["cyclical"] and c["assignees"] and c["date"]
           and today < c["date"] <= last and c["date"] not in skip]
    due.sort(key=lambda c: c["date"])   # stable: keeps list_chores' order within a day
    return [{"id": c["id"], "chore": c["name"], "date": c["date"],
             "members": [m | {"done": False} for m in c["assignees"]]} for c in due]


# --- Colors in use -----------------------------------------------------------

DEFAULT_SHARED_COLOR = "#6b7280"   # until one is chosen on the Members page


def shared_color() -> str:
    """The one color for everything shared: shared calendars' events, shared chores, vacations."""
    return get_setting("shared_color") or DEFAULT_SHARED_COLOR


def set_shared_color(color):
    set_setting("shared_color", color)


def color_owners(exclude_member=None, exclude_shared=False):
    """Every color that must stay distinct: [(label, '#rrggbb')]. Members' colors, and the shared
    color once one has been chosen (the default gray doesn't hold anyone back)."""
    db = get_db()
    owners = [(m["name"], m["color"]) for m in db.execute(
        "SELECT id, name, color FROM members ORDER BY sort_order") if m["id"] != exclude_member]
    chosen = get_setting("shared_color")
    if chosen and not exclude_shared:
        owners.append(("the shared color", chosen))
    return owners


# --- Calendars ---------------------------------------------------------------

_CALENDAR_SELECT = """
    SELECT c.*, m.name AS member_name,
           COALESCE(m.color, (SELECT value FROM settings WHERE key = 'shared_color'), '""" + DEFAULT_SHARED_COLOR + """') AS display_color,
           (SELECT COUNT(*) FROM events_cache e WHERE e.calendar_id = c.id) AS event_count
    FROM calendars c LEFT JOIN members m ON m.id = c.member_id
"""


def list_calendars():
    return get_db().execute(
        _CALENDAR_SELECT + " ORDER BY m.sort_order IS NULL, m.sort_order, c.name COLLATE NOCASE"
    ).fetchall()


def get_calendar(calendar_id):
    return get_db().execute(_CALENDAR_SELECT + " WHERE c.id = ?", (calendar_id,)).fetchone()


def create_calendar(name, url, member_id):
    """member_id=None makes a shared calendar (shown in the shared color)."""
    db = get_db()
    with db:
        cur = db.execute("INSERT INTO calendars (name, url, member_id) VALUES (?, ?, ?)",
                         (name, url, member_id))
    return cur.lastrowid


def update_calendar(calendar_id, name, url, member_id, enabled):
    db = get_db()
    with db:
        old_url = db.execute("SELECT url FROM calendars WHERE id = ?", (calendar_id,)).fetchone()["url"]
        db.execute(
            "UPDATE calendars SET name = ?, url = ?, member_id = ?, enabled = ? WHERE id = ?",
            (name, url, member_id, int(enabled), calendar_id),
        )
        if old_url != url:  # different feed: old events no longer apply
            db.execute("DELETE FROM events_cache WHERE calendar_id = ?", (calendar_id,))
            db.execute("UPDATE calendars SET last_fetched = NULL, last_error = NULL WHERE id = ?",
                       (calendar_id,))


def delete_calendar(calendar_id):
    db = get_db()
    with db:
        db.execute("DELETE FROM calendars WHERE id = ?", (calendar_id,))


# --- Vacations -----------------------------------------------------------------
# Days from start_date to end_date (inclusive) pause chores; the screen is off from noon on
# the first day to noon on the last (app/screen.py). Days before today can't change, since
# rotations count past turns: changing them would change whose turn it is now.

class VacationError(ValueError):
    """A change the vacation rules don't allow. The message is shown to the user."""


def _vacation_dict(row):
    v = dict(row)
    v["start_date"] = date.fromisoformat(row["start_date"])
    v["end_date"] = date.fromisoformat(row["end_date"])
    return v


def list_vacations():
    return [_vacation_dict(r) for r in get_db().execute(
        "SELECT * FROM vacations ORDER BY start_date, end_date, id")]


def get_vacation(vacation_id):
    row = get_db().execute("SELECT * FROM vacations WHERE id = ?", (vacation_id,)).fetchone()
    return _vacation_dict(row) if row else None


def vacation_days() -> set:
    days = set()
    for v in list_vacations():
        days.update(v["start_date"] + timedelta(days=i)
                    for i in range((v["end_date"] - v["start_date"]).days + 1))
    return days


def vacation_started(vacation, today: date) -> bool:
    """Days before today are fixed, so a vacation is "started" once its first day has passed."""
    return vacation["start_date"] < today


def _check_vacation_dates(start: date, end: date, today: date, existing=None):
    if end < start:
        raise VacationError("The last day can't be before the first day.")
    if existing and vacation_started(existing, today):
        if start != existing["start_date"]:
            raise VacationError("This vacation has started, so its first day can't change.")
        if end < today:
            raise VacationError("The last day can't be before today. Use End today instead.")
    elif start < today:
        raise VacationError("A vacation can't start before today.")


def create_vacation(name, start: date, end: date, today: date) -> int:
    _check_vacation_dates(start, end, today)
    db = get_db()
    with db:
        cur = db.execute("INSERT INTO vacations (name, start_date, end_date) VALUES (?, ?, ?)",
                         (name, start.isoformat(), end.isoformat()))
    return cur.lastrowid


def update_vacation(vacation_id, name, start: date, end: date, today: date):
    existing = get_vacation(vacation_id)
    if existing["end_date"] < today:
        raise VacationError("This vacation is over and can't be changed.")
    _check_vacation_dates(start, end, today, existing)
    db = get_db()
    with db:
        db.execute("UPDATE vacations SET name = ?, start_date = ?, end_date = ? WHERE id = ?",
                   (name, start.isoformat(), end.isoformat(), vacation_id))


def end_vacation_today(vacation_id, today: date):
    v = get_vacation(vacation_id)
    if not v["start_date"] <= today <= v["end_date"]:
        raise VacationError("Only a vacation that's on today can be ended early.")
    db = get_db()
    with db:
        db.execute("UPDATE vacations SET end_date = ? WHERE id = ?", (today.isoformat(), vacation_id))


def delete_vacation(vacation_id, today: date):
    if vacation_started(get_vacation(vacation_id), today):
        raise VacationError("This vacation has started, so it can't be deleted. "
                            "Use End today to finish it early.")
    db = get_db()
    with db:
        db.execute("DELETE FROM vacations WHERE id = ?", (vacation_id,))


# --- Display -------------------------------------------------------------------

def events_between(start_iso: str, end_iso: str):
    """Cached events from enabled calendars overlapping [start, end), with colors.

    Dates/times are ISO strings; all-day ("2026-12-02") and timed ("2026-12-02T10:00")
    values compare correctly as strings.
    """
    return get_db().execute(
        """
        SELECT e.start, e.end, e.all_day, e.summary,
               c.name AS calendar, c.url AS url, m.name AS member,
               COALESCE(m.color, ?) AS color
        FROM events_cache e
        JOIN calendars c ON c.id = e.calendar_id
        LEFT JOIN members m ON m.id = c.member_id
        WHERE c.enabled = 1 AND e.start < ? AND COALESCE(e.end, e.start) > ?
        ORDER BY e.start, e.all_day DESC, e.summary
        """,
        (shared_color(), end_iso, start_iso),
    ).fetchall()
