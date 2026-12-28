"""Chore stats: streaks, monthly success, and the admin page."""

from datetime import date, datetime, timedelta

import pytest

from app import db, models
from app.routes import admin

TODAY = date(2026, 12, 9)


@pytest.fixture
def ctx(app):
    with app.test_request_context():
        models.set_setting("chore_history_start", "2026-10-01")
        models.set_setting("chore_history_through", "2026-12-08")
        yield


@pytest.fixture
def alex(ctx):
    return models.create_member("Alex", "#e6194b")


def add(member, day, *results):
    """History rows for one day: True = done, False = missed."""
    with db.get_db() as conn:
        conn.executemany(
            "INSERT INTO chore_history VALUES (?, ?, ?, ?, 'Old name', ?)",
            [(day.isoformat(), 100 + i, member, f"Chore {i}", f"{day}T18:00:00" if done else None)
             for i, done in enumerate(results)])


def ago(days):
    return TODAY - timedelta(days=days)


def stats(member, **kwargs):
    return next(s for s in models.chore_stats(TODAY, **kwargs)["members"] if s["member"]["id"] == member)


def percents(member):
    return [m["percent"] for m in stats(member)["months"]]


# --- Monthly success -------------------------------------------------------------

def test_months(alex):
    add(alex, date(2026, 10, 31), True, False)
    add(alex, date(2026, 12, 1), True, True, False)
    assert models.chore_stats(TODAY)["months"] == [date(2026, 12, 1), date(2026, 11, 1), date(2026, 10, 1)]
    assert stats(alex)["months"] == [{"done": 2, "assigned": 3, "percent": 66},
                                     {"done": 0, "assigned": 0, "percent": None},
                                     {"done": 1, "assigned": 2, "percent": 50}]


def test_month_limit(alex):
    models.set_setting("chore_history_start", "2025-01-15")
    months = models.chore_stats(TODAY)["months"]
    assert len(months) == 6 and months[-1] == date(2026, 7, 1)


def test_almost_perfect_is_not_100(alex):
    add(alex, ago(1), *[True] * 199, False)
    assert percents(alex)[0] == 99


def test_only_complete_days_count(alex):
    add(alex, date(2026, 9, 30), True)          # before the history was complete
    add(alex, date(2026, 10, 1), False)
    add(alex, TODAY, True)                      # not over yet
    assert percents(alex) == [None, None, 0]


# --- Streaks -----------------------------------------------------------------------

def test_no_history(alex):
    assert stats(alex)["streak"] == 0


def test_a_miss_ends_the_streak(alex):
    add(alex, ago(4), True)
    add(alex, ago(3), True, False)              # one of two isn't enough
    add(alex, ago(2), True, True)
    add(alex, ago(1), True)
    assert stats(alex)["streak"] == 2


def test_missed_yesterday(alex):
    add(alex, ago(2), True)
    add(alex, ago(1), False)
    assert stats(alex)["streak"] == 0


def test_days_without_chores_are_passed_over(alex):
    add(alex, ago(20), False)
    add(alex, ago(12), True)
    add(alex, ago(5), True)
    assert stats(alex)["streak"] == 2


def test_streaks_are_per_member(alex):
    blair = models.create_member("Blair", "#000075")
    add(alex, ago(1), True)
    add(blair, ago(1), False)
    assert (stats(alex)["streak"], stats(blair)["streak"]) == (1, 0)


def test_today_counts_once_everything_is_done(alex):
    add(alex, ago(1), True)
    chores = [models.create_dated_chores(name, [alex], [TODAY])[0] for name in ("Rake", "Attic")]
    seen = [stats(alex)["streak"]]
    for chore in chores:
        assert models.set_chore_done(chore, alex, TODAY, True, datetime(2026, 12, 9, 18))
        seen.append(stats(alex)["streak"])
    assert seen == [1, 1, 2]


def test_vacation_keeps_the_streak(alex):
    models.create_rotating_chore("Dishes", [alex], list(range(7)), alex, ago(6))
    models.create_vacation("Trip", ago(4), ago(2), ago(5))
    models.set_setting("chore_history_through", ago(7).isoformat())
    for days in (6, 5, 1):
        assert models.set_chore_done(1, alex, ago(days), True, datetime(2026, 12, 9))
    assert models.record_chore_history(TODAY) == 0
    assert stats(alex)["streak"] == 3


# --- Last two weeks ------------------------------------------------------------------

def test_recent_percent(alex):
    assert stats(alex)["recent_percent"] is None
    add(alex, ago(15), False)                   # too old
    add(alex, ago(14), False)
    add(alex, ago(1), True, True)
    add(alex, TODAY, False)                     # not over yet
    assert stats(alex)["recent_percent"] == 66


# --- Members -------------------------------------------------------------------------

def test_renamed_and_deleted_members(alex):
    blair = models.create_member("Blair", "#000075")
    add(alex, ago(1), True)
    add(blair, ago(1), True)
    models.update_member(alex, "Alexis", "#e6194b")
    models.delete_member(blair, TODAY)
    [only] = models.chore_stats(TODAY)["members"]
    assert (only["member"]["name"], only["streak"], only["months"][0]["percent"]) == ("Alexis", 1, 100)


# --- Page ------------------------------------------------------------------------------

@pytest.fixture
def page(authed_client, monkeypatch):
    monkeypatch.setattr(admin, "today", lambda: TODAY)

    def get():
        resp = authed_client.get("/admin/stats")
        assert resp.status_code == 200
        return " ".join(resp.get_data(as_text=True).split())
    return get


def test_page_needs_the_pin(client):
    assert client.get("/admin/stats").status_code == 302
    assert client.post("/admin/stats/display", data={"on": "on"}).status_code == 302
    assert client.post("/admin/stats/display/1").status_code == 302
    assert client.get("/api/display").json["chore_stats"] is None


def test_display_switch(authed_client):
    def switch(**form):
        html = authed_client.post("/admin/stats/display", data=form, follow_redirects=True).get_data(as_text=True)
        return 'name="on" checked' in html

    with authed_client.application.test_request_context():
        models.create_member("Alex", "#e6194b")
    assert authed_client.get("/api/display").json["chore_stats"] is None     # off until switched on
    assert switch(on="on")
    assert authed_client.get("/api/display").json["chore_stats"] == [
        {"name": "Alex", "color": "#e6194b", "text": "#ffffff", "avatar": None, "streak": 0, "percent": None}]
    assert not switch()
    assert authed_client.get("/api/display").json["chore_stats"] is None


def test_pick_who_is_on_the_display(authed_client):
    def shown():
        stats = authed_client.get("/api/display").json["chore_stats"]
        return stats and [s["name"] for s in stats]

    def switch(url, **form):
        return authed_client.post(url, data=form, follow_redirects=True).get_data(as_text=True)

    with authed_client.application.test_request_context():
        alex = models.create_member("Alex", "#e6194b")
        blair = models.create_member("Blair", "#4363d8")
    assert "Who to show" not in authed_client.get("/admin/stats").get_data(as_text=True)
    html = switch("/admin/stats/display", on="on")
    assert "Who to show" in html and html.count('name="on" checked') == 3
    assert shown() == ["Alex", "Blair"]                       # everyone, until switched off

    html = switch(f"/admin/stats/display/{alex}")
    assert html.count('name="on" checked') == 2
    assert "Alex" in html.split("Current streaks")[1]   # still on this page
    assert shown() == ["Blair"]

    switch("/admin/stats/display")                            # the choice outlasts the main switch
    switch("/admin/stats/display", on="on")
    assert shown() == ["Blair"]

    assert "Everyone is switched off" in switch(f"/admin/stats/display/{blair}")
    assert shown() is None
    switch(f"/admin/stats/display/{alex}", on="on")
    assert shown() == ["Alex"]
    assert authed_client.post("/admin/stats/display/999").status_code == 404


def test_display_shows_longest_streak_first(dev_app):
    with dev_app.test_request_context():
        models.set_setting("chore_history_start", "2026-10-01")
        models.set_stats_on_display(True)
        a, b, c = (models.create_member(n, "#e6194b") for n in ("Alex", "Blair", "Casey"))
        add(a, ago(1), False)
        for days in (1, 2):
            add(c, ago(days), True)
    shown = dev_app.test_client().get(f"/api/display?date={TODAY}").json["chore_stats"]
    assert [(s["name"], s["streak"], s["percent"]) for s in shown] == [
        ("Casey", 2, 100), ("Alex", 0, 0), ("Blair", 0, None)]


def test_display_without_members(app, client):
    with app.test_request_context():
        models.set_stats_on_display(True)
    assert client.get("/api/display").json["chore_stats"] is None


def test_page_without_members(page):
    assert "No members yet" in page()


def test_page_records_yesterdays_misses(app, page):
    with app.test_request_context():
        alex = models.create_member("Alex", "#e6194b")
        models.set_setting("chore_history_start", ago(1).isoformat())
        models.set_setting("chore_history_through", ago(2).isoformat())
    assert "Nothing yet" in page()
    with app.test_request_context():
        models.set_setting("chore_history_through", ago(2).isoformat())
        done, _missed = (models.create_dated_chores(n, [alex], [ago(1)])[0] for n in ("Rake", "Attic"))
        models.set_chore_done(done, alex, ago(1), True, datetime(2026, 12, 8, 18))
    html = page()
    assert "<strong>50%</strong>" in html and "1 of 2" in html and "0 days" in html
    assert page() == html
