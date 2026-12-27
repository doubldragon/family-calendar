"""Checking chores off: /chores (phones), its API, the display's view of it, and the QR code."""

from datetime import date, datetime

import pytest

from app import auth, db, models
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
    """A phone signed in as the admin. Members' own sign-in is in test_member_pins.py."""
    client = dev_app.test_client()
    with dev_app.test_request_context():
        models.set_setting("admin_pin_hash", "not a real hash")
        client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {auth.device_token()}"
    return client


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
    html = web.get(f"/chores/view?date={TODAY}").text
    today, tomorrow = html.split('id="stats"')[0].split("Tomorrow's Chores")
    # Today: a row per person, in the usual order even though Dishes is done
    assert today.count('type="checkbox"') == 3 and today.count(" checked>") == 1
    assert today.index("Dishes") < today.index("Rake")
    assert 'class="initial"' not in today
    # Tomorrow: Attic is one shared bar with two circles, and nothing can be checked
    assert "checkbox" not in tomorrow
    assert tomorrow.count("Attic") == 1 and tomorrow.count('class="initial"') == 2
    assert "Dishes" in tomorrow and "Blair" in tomorrow


def test_page_with_no_chores(web):
    html = web.get("/chores/view").text
    assert "No chores today" in html and "No chores tomorrow" in html


# --- History -------------------------------------------------------------------
# Wednesday 2026-12-09 is the first day to record. A blank completion is a missed chore.

D9, D10, D11, D12 = (date(2026, 12, d) for d in (9, 10, 11, 12))


@pytest.fixture
def ctx(dev_app, ids):
    with dev_app.test_request_context():
        models.set_setting("chore_history_through", "2026-12-08")
        yield


def check(ids, chore, member, day=D9, done=True):
    assert models.set_chore_done(ids[chore], ids[member], day, done, datetime(2026, 12, day.day, 18))


def history(day=None):
    return [(r["date"][-2:], r["chore_name"], r["member_name"], r["completed_at"] is not None)
            for r in db.get_db().execute("SELECT * FROM chore_history ORDER BY date, chore_name, member_name")
            if day is None or r["date"] == day.isoformat()]


def test_missed_chores_are_recorded_after_the_day(ctx, ids):
    check(ids, "rake", "blair")
    assert models.record_chore_history(D9) == 0                # the day isn't over
    assert history() == [("09", "Rake", "Blair", True)]
    assert models.record_chore_history(D10) == 2
    expected = [("09", "Dishes", "Alex", False), ("09", "Rake", "Alex", False), ("09", "Rake", "Blair", True)]
    assert history() == expected
    assert models.record_chore_history(D10) == 0               # twice is fine
    assert history() == expected


def test_unchecked_again_counts_as_missed(ctx, ids):
    check(ids, "dishes", "alex")
    check(ids, "dishes", "alex", done=False)
    assert history() == []
    models.record_chore_history(D10)
    assert ("09", "Dishes", "Alex", False) in history()


def test_changes_during_the_day(ctx, ids):
    check(ids, "rake", "alex")
    models.delete_chore(ids["rake"])                           # Alex had done it, Blair hadn't
    models.update_rotating_chore(ids["dishes"], "Plates", [ids["alex"], ids["blair"]],
                                 list(range(7)), ids["blair"], D9)
    models.record_chore_history(D10)
    assert history() == [("09", "Plates", "Blair", False), ("09", "Rake", "Alex", True)]


def test_rotation_changed_after_the_day_is_left_out(ctx, ids):
    models.update_rotating_chore(ids["dishes"], "Dishes", [ids["alex"], ids["blair"]],
                                 list(range(7)), ids["alex"], D10)
    models.create_rotating_chore("New", [ids["alex"]], list(range(7)), ids["alex"], D10)
    models.record_chore_history(D10)
    assert {row[1] for row in history()} == {"Rake"}


def test_recorded_days_survive_edits_and_deletions(ctx, ids):
    check(ids, "dishes", "alex")
    models.record_chore_history(D10)
    before = history()
    models.update_dated_chore(ids["rake"], "Leaves", [ids["blair"]], D9)
    models.delete_chore(ids["dishes"])
    models.delete_member(ids["alex"], D10)
    assert history() == before and len(before) == 3
    models.record_chore_history(D11)
    assert history(D9) == before
    # A new chore or person doesn't take over a deleted one's history
    assert models.create_member("Casey", "#3cb44b") > ids["blair"]
    last = models.create_dated_chores("X", [ids["blair"]], [D11])[0]
    models.delete_chore(last)
    assert models.create_dated_chores("Y", [ids["blair"]], [D11])[0] > last


def test_skipped_nights_are_caught_up(ctx, ids):
    check(ids, "dishes", "alex")                               # 9th: in use. 10th: no checks at all
    models.record_chore_history(D12)
    assert history(D9) == [("09", "Dishes", "Alex", True), ("09", "Rake", "Alex", False),
                           ("09", "Rake", "Blair", False)]
    assert history(D10) == []                                  # the Pi was probably off
    assert history(D11) == [("11", "Dishes", "Alex", False)]   # yesterday always counts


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
