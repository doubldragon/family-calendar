"""Chore admin pages and database behaviour (re-anchoring, member deletion)."""

from datetime import date, timedelta

import pytest

from app import models
from app.routes import admin as admin_routes

WED = date(2026, 12, 2)
MON = date(2026, 12, 7)


@pytest.fixture
def clock(monkeypatch):
    """Settable 'today' for the admin routes."""
    state = {"today": WED}
    monkeypatch.setattr(admin_routes, "today", lambda: state["today"])
    return state


@pytest.fixture
def family(authed_client, app):
    for name, color in [("Alex", "#e6194b"), ("Blair", "#3cb44b"), ("Casey", "#4363d8")]:
        authed_client.post("/admin/members", data={"name": name, "color": color})
    with app.app_context():
        return {m["name"]: m["id"] for m in models.list_members()}


def add_rotating(client, name, people, weekdays, next_up=None):
    data = {"kind": "rotating", "name": name, "assignees": people,
            "weekdays": [str(d) for d in weekdays]}
    if next_up is not None:
        data["next_up"] = next_up
    return client.post("/admin/chores", data=data, follow_redirects=True)


def turns(app, chore_name, start, count, step=timedelta(weeks=1)):
    with app.app_context():
        out = []
        for i in range(count):
            bars = [b for b in models.chores_for_day(start + i * step) if b["chore"] == chore_name]
            out.append(bars[0]["members"][0]["name"] if bars else None)
        return out


def chore_id(app, name):
    with app.app_context():
        return next(c["id"] for c in models.list_chores() if c["name"] == name)


def test_chores_requires_pin(client):
    assert client.get("/admin/chores").status_code == 302


def test_create_rotating_first_person_starts(authed_client, app, family, clock):
    resp = add_rotating(authed_client, "Trash", [family["Blair"], family["Alex"]], [0])
    assert b"Added Trash" in resp.data
    # Order chosen on screen (Blair, Alex) is the rotation order
    assert turns(app, "Trash", MON, 3) == ["Blair", "Alex", "Blair"]


def test_create_rotating_with_next_up(authed_client, app, family, clock):
    people = [family["Alex"], family["Blair"], family["Casey"]]
    add_rotating(authed_client, "Dishes", people, [0], next_up=family["Casey"])
    assert turns(app, "Dishes", MON, 3) == ["Casey", "Alex", "Blair"]


def test_rotating_validation(authed_client, family, clock):
    assert b"at least one day" in add_rotating(authed_client, "X", [family["Alex"]], []).data
    assert b"at least one person" in add_rotating(authed_client, "X", [], [0]).data
    assert b"name is required" in add_rotating(authed_client, " ", [family["Alex"]], [0]).data
    # Unknown member ids are ignored rather than crashing
    assert b"at least one person" in add_rotating(authed_client, "X", ["999"], [0]).data


def test_create_dated_makes_separate_entries(authed_client, app, family, clock):
    resp = authed_client.post("/admin/chores", data={
        "kind": "dated", "name": "Clean garage",
        "assignees": [family["Alex"], family["Blair"]],
        "dates": ["2026-12-05", "2026-12-12", "2026-12-05", ""],
    }, follow_redirects=True)
    assert b"on 2 dates" in resp.data  # duplicate date collapsed, blank ignored
    with app.app_context():
        dated = [c for c in models.list_chores() if not c["cyclical"]]
        assert sorted(c["date"].isoformat() for c in dated) == ["2026-12-05", "2026-12-12"]
        bars = models.chores_for_day(date(2026, 12, 5))
        assert [(b["chore"], [m["name"] for m in b["members"]]) for b in bars] == [
            ("Clean garage", ["Alex", "Blair"])]
        assert models.chores_for_day(date(2026, 12, 6)) == []


def test_dated_validation(authed_client, family, clock):
    base = {"kind": "dated", "name": "X", "assignees": [family["Alex"]]}
    assert b"Pick a date" in authed_client.post("/admin/chores", data={**base, "dates": [""]},
                                                follow_redirects=True).data
    assert b"isn&#39;t valid" in authed_client.post("/admin/chores", data={**base, "dates": ["12/5"]},
                                                    follow_redirects=True).data


def test_edit_keeps_next_person_when_order_changes(authed_client, app, family, clock):
    a, b, c = family["Alex"], family["Blair"], family["Casey"]
    add_rotating(authed_client, "Dishes", [a, b, c], [0])
    # Two Mondays pass: A, B have gone; C is next.
    clock["today"] = MON + timedelta(weeks=2)
    cid = chore_id(app, "Dishes")
    page = authed_client.get(f"/admin/chores/{cid}/edit").data
    assert f'data-selected="{c}"'.encode() in page  # form defaults Next up to Casey

    # Reorder to C, B, A and add Tuesday, keeping Casey next.
    authed_client.post(f"/admin/chores/{cid}/edit", data={
        "kind": "rotating", "name": "Dishes", "assignees": [c, b, a],
        "weekdays": ["0", "1"], "next_up": c})
    start = clock["today"]  # a Monday
    assert turns(app, "Dishes", start, 4, step=timedelta(days=1))[:2] == ["Casey", "Blair"]
    assert turns(app, "Dishes", start + timedelta(weeks=1), 2, step=timedelta(days=1)) == ["Alex", "Casey"]


def test_edit_can_choose_a_different_next_up(authed_client, app, family, clock):
    a, b = family["Alex"], family["Blair"]
    add_rotating(authed_client, "Dog", [a, b], [0])
    cid = chore_id(app, "Dog")
    authed_client.post(f"/admin/chores/{cid}/edit", data={
        "kind": "rotating", "name": "Dog", "assignees": [a, b], "weekdays": ["0"], "next_up": b})
    assert turns(app, "Dog", MON, 2) == ["Blair", "Alex"]


def test_edit_dated_chore(authed_client, app, family, clock):
    authed_client.post("/admin/chores", data={
        "kind": "dated", "name": "Dentist", "assignees": [family["Alex"]], "dates": ["2026-12-05"]})
    cid = chore_id(app, "Dentist")
    resp = authed_client.post(f"/admin/chores/{cid}/edit", data={
        "kind": "dated", "name": "Dentist", "assignees": [family["Blair"]],
        "dates": ["2026-12-06", "2026-12-07"]}, follow_redirects=True)
    assert b"has one date" in resp.data
    authed_client.post(f"/admin/chores/{cid}/edit", data={
        "kind": "dated", "name": "Dentist", "assignees": [family["Blair"]], "dates": ["2026-12-06"]})
    with app.app_context():
        c = models.get_chore(cid)
        assert c["date"] == date(2026, 12, 6)
        assert [m["name"] for m in c["assignees"]] == ["Blair"]


def test_delete_chore(authed_client, app, family, clock):
    add_rotating(authed_client, "Trash", [family["Alex"]], [0])
    cid = chore_id(app, "Trash")
    assert b"Deleted Trash" in authed_client.post(f"/admin/chores/{cid}/delete",
                                                  follow_redirects=True).data
    with app.app_context():
        assert models.list_chores() == []


def test_deleting_next_up_member_passes_turn_on(authed_client, app, family, clock):
    a, b, c = family["Alex"], family["Blair"], family["Casey"]
    add_rotating(authed_client, "Dishes", [a, b, c], [0])
    clock["today"] = MON + timedelta(days=1)  # Alex did Monday; Blair is next
    authed_client.post(f"/admin/members/{b}/delete")
    assert turns(app, "Dishes", MON + timedelta(weeks=1), 3) == ["Casey", "Alex", "Casey"]


def test_deleting_other_member_keeps_next_up(authed_client, app, family, clock):
    a, b, c = family["Alex"], family["Blair"], family["Casey"]
    add_rotating(authed_client, "Dishes", [a, b, c], [0])
    clock["today"] = MON + timedelta(days=1)  # Blair is next
    authed_client.post(f"/admin/members/{a}/delete")
    assert turns(app, "Dishes", MON + timedelta(weeks=1), 3) == ["Blair", "Casey", "Blair"]


def test_chores_page_lists_both_kinds(authed_client, family, clock):
    add_rotating(authed_client, "Trash", [family["Alex"], family["Blair"]], [0])
    authed_client.post("/admin/chores", data={"kind": "dated", "name": "Old job",
                       "assignees": [family["Alex"]], "dates": ["2026-11-01"]})
    authed_client.post("/admin/chores", data={"kind": "dated", "name": "Mom's car",
                       "assignees": [family["Casey"]], "dates": ["2026-12-02"]})
    page = authed_client.get("/admin/chores").data.decode()
    assert "Mon · Trash" not in page and "Trash" in page and "· Mon" in page
    assert "Past (1)" in page and "Old job" in page
    assert "Today" in page
    # Apostrophe in a name doesn't break the delete confirmation's JS
    assert "Delete Mom\\u0027s car" in page
