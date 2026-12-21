"""Vacations: editing rules, paused chores, the display, and the admin card."""

from datetime import date, datetime

import pytest

from app import models, scheduler
from app.routes import admin as admin_routes

D = lambda day: date(2026, 12, day)   # noqa: E731
TODAY = D(20)


@pytest.fixture
def ctx(dev_app):
    with dev_app.test_request_context():
        yield


@pytest.fixture
def home(ctx):
    """Alex and Blair take turns at Dishes every day, Alex first on the 20th; Rake on the 23rd."""
    a = models.create_member("Alex", "#e6194b")
    b = models.create_member("Blair", "#000075")
    models.create_rotating_chore("Dishes", [a, b], list(range(7)), a, TODAY)
    models.create_dated_chores("Rake", [a, b], [D(23)])
    return {"alex": a, "blair": b}


def names(day):
    return [(bar["chore"], [m["name"] for m in bar["members"]]) for bar in models.chores_for_day(day)]


# --- Rules about the past -----------------------------------------------------------------

def test_can_not_start_in_the_past_or_end_before_starting(ctx):
    with pytest.raises(models.VacationError, match="before today"):
        models.create_vacation("Late", D(19), D(22), TODAY)
    with pytest.raises(models.VacationError, match="before the first day"):
        models.create_vacation("Backwards", D(24), D(22), TODAY)
    models.create_vacation("Today", TODAY, TODAY, TODAY)


def test_a_started_vacation_keeps_its_past(ctx):
    vid = models.create_vacation("Trip", D(18), D(25), D(18))
    with pytest.raises(models.VacationError, match="can't be deleted"):
        models.delete_vacation(vid, TODAY)
    with pytest.raises(models.VacationError, match="first day can't change"):
        models.update_vacation(vid, "Trip", D(19), D(25), TODAY)
    with pytest.raises(models.VacationError, match="before today"):
        models.update_vacation(vid, "Trip", D(18), D(19), TODAY)
    models.update_vacation(vid, "Longer trip", D(18), D(27), TODAY)
    models.end_vacation_today(vid, TODAY)
    assert models.get_vacation(vid)["end_date"] == TODAY
    with pytest.raises(models.VacationError, match="over"):
        models.update_vacation(vid, "Trip", D(18), D(30), D(21))


def test_a_future_or_same_day_vacation_can_be_deleted(ctx):
    for start in (TODAY, D(22)):
        vid = models.create_vacation("Trip", start, D(26), TODAY)
        models.delete_vacation(vid, TODAY)
    assert models.list_vacations() == []
    with pytest.raises(models.VacationError, match="on today"):
        models.end_vacation_today(models.create_vacation("Later", D(22), D(23), TODAY), TODAY)


# --- Chores are paused ------------------------------------------------------------------

def test_chores_pause_and_the_rotation_picks_up(home):
    assert names(D(21)) == [("Dishes", ["Blair"])]
    models.create_vacation("Trip", D(21), D(23), TODAY)
    assert [names(D(d)) for d in (21, 22, 23)] == [[], [], []]     # Rake on the 23rd is hidden too
    assert names(D(24)) == [("Dishes", ["Blair"])]                 # still Blair's turn
    assert models.upcoming_dated_chores(TODAY, 3) == []
    dishes = models.list_chores()[0]
    person, day = models.chore_next_up(dishes, D(21))
    assert (person["name"], day) == ("Blair", D(24))
    assert [d for d, _ in models.chore_upcoming(dishes, TODAY, 3)] == [D(20), D(24), D(25)]


def test_nothing_is_recorded_for_vacation_days(home):
    models.set_setting("chore_history_through", "2026-12-20")
    models.create_vacation("Trip", D(21), D(22), TODAY)
    assert models.record_chore_history(D(23)) == 0
    assert models.record_chore_history(D(24)) == 3                 # the 23rd: Dishes, and Rake for two
    rows = models.get_db().execute("SELECT DISTINCT date FROM chore_history").fetchall()
    assert [r[0] for r in rows] == ["2026-12-23"]


# --- Display --------------------------------------------------------------------------

def test_vacation_is_an_all_day_event_in_the_shared_color(dev_app, home):
    models.create_vacation("Disney", D(21), D(23), TODAY)
    models.set_shared_color("#911eb4")
    event = dev_app.test_client().get("/api/display?date=2026-12-20").json["events"][0]
    assert event == {"start": "2026-12-21", "end": "2026-12-24", "all_day": True, "summary": "Disney",
                     "who": "Vacation", "color": "#911eb4", "text": event["text"]}


@pytest.mark.parametrize("when, on", [
    ("date=2026-12-21&time=11:00", True), ("date=2026-12-21&time=13:00", False),
    ("date=2026-12-22&time=09:00", False), ("date=2026-12-23&time=12:30", True),
    ("date=2026-12-23&time=23:30", False),                         # nightly schedule (23:00)
])
def test_screen_on_in_the_api(dev_app, ctx, when, on):
    models.create_vacation("Trip", D(21), D(23), TODAY)
    assert dev_app.test_client().get(f"/api/display?{when}").json["screen_on"] is on


def test_album_check_is_skipped_while_the_screen_is_off(dev_app, ctx, monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler.photos, "sync_all", lambda conn, root: calls.append(1))
    settings = dev_app.config["SETTINGS"]
    for hour, expected in ((10, 1), (2, 1)):
        monkeypatch.setattr(scheduler, "datetime", type("dt", (datetime,), {
            "now": classmethod(lambda cls, h=hour: datetime(2026, 12, 20, h))}))
        scheduler.refresh_photos(dev_app.config["DATABASE"], "/nonexistent", settings)
    assert calls == [1]                                            # 2 am: screen off, skipped
    models.create_vacation("Trip", TODAY, D(22), TODAY)
    monkeypatch.setattr(scheduler, "datetime", type("dt", (datetime,), {
        "now": classmethod(lambda cls: datetime(2026, 12, 21, 10))}))
    scheduler.refresh_photos(dev_app.config["DATABASE"], "/nonexistent", settings)
    assert calls == [1]                                            # on vacation: skipped


# --- Admin card -------------------------------------------------------------------------

@pytest.fixture
def admin(authed_client, monkeypatch):
    state = {"today": TODAY}
    monkeypatch.setattr(admin_routes, "today", lambda: state["today"])
    authed_client.state = state
    return authed_client


def add(client, name="Disney", start="2026-12-21", end="2026-12-23"):
    return client.post("/admin/vacations", data={"name": name, "start_date": start, "end_date": end},
                       follow_redirects=True)


def test_vacations_need_the_pin(client):
    assert client.post("/admin/vacations", data={"name": "x"}).status_code in (302, 303)
    assert "/admin" in client.post("/admin/vacations", data={"name": "x"}).location


def test_add_edit_end_and_delete(admin, app):
    page = add(admin).text
    assert "Added the vacation Disney" in page and "Mon Dec 21 – Wed Dec 23" in page
    with app.app_context():
        vid = models.list_vacations()[0]["id"]
    assert "Delete</button>" in page and "End today" not in page
    resp = admin.post(f"/admin/vacations/{vid}/edit", data={"name": "Disney World", "start_date": "2026-12-21",
                                                             "end_date": "2026-12-26"}, follow_redirects=True)
    assert "Saved Disney World" in resp.text
    admin.state["today"] = D(22)                                   # it has started
    page = admin.get("/admin/calendars").text
    assert "End today" in page and "on now" in page
    edit = admin.get(f"/admin/vacations/{vid}/edit").text
    assert "disabled" in edit and "first day can't change" in edit
    assert "so it can&#39;t be deleted" in admin.post(f"/admin/vacations/{vid}/delete", follow_redirects=True).text
    assert "ends today" in admin.post(f"/admin/vacations/{vid}/end", follow_redirects=True).text
    admin.state["today"] = D(23)
    page = admin.get("/admin/calendars").text
    assert "Past (1)" in page
    assert "over" in admin.get(f"/admin/vacations/{vid}/edit", follow_redirects=True).text


@pytest.mark.parametrize("fields, message", [
    ({"name": ""}, "Give the vacation a name"),
    ({"name": "x" * 41}, "40 characters"),
    ({"start": "2026-12-19"}, "can&#39;t start before today"),
    ({"end": "2026-12-20"}, "before the first day"),
    ({"end": "soon"}, "Pick a first and last day"),
])
def test_add_validation(admin, fields, message):
    page = add(admin, **fields).text
    assert message in page and "Added the vacation" not in page


def test_pages_point_to_the_shared_color(admin, app):
    with app.app_context():
        models.set_shared_color("#911eb4")
    page = admin.get("/admin/calendars").text
    assert page.count("set on the") == 2 and "background: #911eb4" in page   # calendar form and Vacations
    members = admin.get("/admin/members").text
    assert "Shared color" in members and 'value="#911eb4"' in members
