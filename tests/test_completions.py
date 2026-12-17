"""Checking chores off: /chores (phones), its API, the display's view of it, and the QR code."""

from datetime import date

import pytest

from app import db, models
from app.routes import display

TODAY = "2026-12-09"


@pytest.fixture
def ids(dev_app):
    """Alex has Dishes today (Blair tomorrow); both have Rake today and Attic tomorrow."""
    with dev_app.test_request_context():
        a = models.create_member("Alex", "#e6194b")
        b = models.create_member("Blair", "#000075")
        dishes = models.create_rotating_chore("Dishes", [a, b], list(range(7)), a, date(2026, 12, 9))
        rake = models.create_dated_chores("Rake", [a, b], [date(2026, 12, 9)])[0]
        attic = models.create_dated_chores("Attic", [a, b], [date(2026, 12, 10)])[0]
    return {"alex": a, "blair": b, "dishes": dishes, "rake": rake, "attic": attic}


@pytest.fixture
def web(dev_app):
    return dev_app.test_client()   # never logged in: no PIN needed


def mark(web, chore, member, done=True, day=TODAY):
    return web.put(f"/api/chores/{chore}/done?date={TODAY}",
                   json={"member_id": member, "date": day, "done": done}).status_code


def shown(web, day=TODAY):
    return [(c["chore"], c["done"], [m["done"] for m in c["members"]])
            for c in web.get(f"/api/chores?date={day}").json["chores"]]


def test_finished_chores_go_last_and_come_back(web, ids):
    assert shown(web) == [("Dishes", False, [False]), ("Rake", False, [False, False])]
    assert mark(web, ids["dishes"], ids["alex"]) == 200
    assert shown(web) == [("Rake", False, [False, False]), ("Dishes", True, [True])]
    assert mark(web, ids["dishes"], ids["alex"]) == 200          # twice is fine
    assert mark(web, ids["dishes"], ids["alex"], done=False) == 200
    assert shown(web) == [("Dishes", False, [False]), ("Rake", False, [False, False])]


def test_shared_chore_is_finished_when_everyone_is(web, ids):
    mark(web, ids["rake"], ids["blair"])
    assert shown(web)[1] == ("Rake", False, [False, True])
    mark(web, ids["rake"], ids["alex"])
    assert shown(web)[1] == ("Rake", True, [True, True])


def test_full_display_api_agrees(web, ids):
    mark(web, ids["dishes"], ids["alex"])
    assert web.get(f"/api/display?date={TODAY}").json["chores"] == web.get(f"/api/chores?date={TODAY}").json["chores"]


def test_completion_is_for_one_day_only(web, ids):
    mark(web, ids["dishes"], ids["alex"])
    assert ("Dishes", False, [False]) in shown(web, "2026-12-11")   # Alex's next turn


def test_only_todays_own_chores(web, ids):
    assert mark(web, ids["dishes"], ids["alex"], day="2026-12-08") == 409   # page left open overnight
    assert mark(web, ids["attic"], ids["alex"], day="2026-12-10") == 409    # ahead of time
    assert mark(web, ids["attic"], ids["alex"]) == 409                      # not scheduled today
    assert mark(web, ids["dishes"], ids["blair"]) == 409                    # not Blair's turn
    assert mark(web, 999, ids["alex"]) == 409


@pytest.mark.parametrize("kwargs", [
    {"data": {"member_id": "1", "date": TODAY, "done": "true"}},    # a plain form, e.g. from another site
    {"json": {"member_id": "1", "date": TODAY, "done": True}},
    {"json": {"member_id": 1, "date": TODAY}},
    {"json": [1]},
])
def test_bad_requests(web, ids, kwargs):
    assert web.put(f"/api/chores/{ids['dishes']}/done?date={TODAY}", **kwargs).status_code == 400


def test_page(web, ids):
    mark(web, ids["dishes"], ids["alex"])
    html = web.get(f"/chores?date={TODAY}").text
    today, tomorrow = html.split("Tomorrow's Chores")
    # Today: a row per person, in the usual order even though Dishes is done
    assert today.count('type="checkbox"') == 3 and today.count(" checked>") == 1
    assert today.index("Dishes") < today.index("Rake")
    assert 'class="initial"' not in today
    # Tomorrow: Attic is one shared bar with two circles, and nothing can be checked
    assert "checkbox" not in tomorrow
    assert tomorrow.count("Attic") == 1 and tomorrow.count('class="initial"') == 2
    assert "Dishes" in tomorrow and "Blair" in tomorrow


def test_page_with_no_chores(web):
    html = web.get("/chores").text
    assert "No chores today" in html and "No chores tomorrow" in html


def test_deleting_chore_or_member_removes_completions(dev_app, web, ids):
    for member in ("alex", "blair"):
        mark(web, ids["rake"], ids[member])
    mark(web, ids["dishes"], ids["alex"])
    with dev_app.test_request_context():
        count = lambda: db.get_db().execute("SELECT COUNT(*) FROM chore_completions").fetchone()[0]
        assert count() == 3
        models.delete_chore(ids["dishes"])
        assert count() == 2
        with db.get_db() as conn:
            conn.execute("DELETE FROM members WHERE id = ?", (ids["alex"],))
        assert count() == 1


def test_qr_code(web, monkeypatch):
    monkeypatch.setattr(display, "_lan_ip", lambda: "192.168.1.50")
    api = web.get("/api/display", base_url="http://localhost:5000").json
    assert api["chores_url"] == "http://192.168.1.50:5000/chores"
    resp = web.get("/chores-qr.svg")
    assert resp.status_code == 200 and resp.mimetype == "image/svg+xml" and b"viewBox" in resp.data


def test_no_qr_code_without_a_network(web, monkeypatch):
    monkeypatch.setattr(display, "_lan_ip", lambda: None)
    assert web.get("/api/display").json["chores_url"] is None
    assert web.get("/chores-qr.svg").status_code == 404
