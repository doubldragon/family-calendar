"""Calendar admin pages, shared calendars and color rules across members/calendars."""

from pathlib import Path

import pytest

from app import ics, models
from app.db import connect

SAMPLE = (Path(__file__).parent / "fixtures" / "sample.ics").read_bytes()


@pytest.fixture
def feeds(monkeypatch):
    """Fake network: maps URL -> bytes or FetchError message."""
    table = {}

    def fetch(url):
        result = table.get(url, ics.FetchError("Calendar not found (404)."))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(ics, "fetch", fetch)
    return table


@pytest.fixture
def family(authed_client, app):
    for name, color in [("Alex", "#e6194b"), ("Blair", "#3cb44b")]:
        authed_client.post("/admin/members", data={"name": name, "color": color})
    with app.app_context():
        return {m["name"]: m["id"] for m in models.list_members()}


@pytest.fixture
def db(app):
    conn = connect(app.config["DATABASE"])
    yield conn
    conn.close()


def add(client, name, url, owner, color=None):
    data = {"name": name, "url": url, "owner": owner}
    if color:
        data["color"] = color
    return client.post("/admin/calendars", data=data, follow_redirects=True)


def test_requires_pin(client):
    assert client.get("/admin/calendars").status_code == 302


def test_add_member_calendar_fetches_immediately(authed_client, db, family, feeds):
    feeds["https://p01-caldav.icloud.com/published/2/abc"] = SAMPLE
    resp = add(authed_client, "Alex school", "webcal://p01-caldav.icloud.com/published/2/abc", family["Alex"])
    assert b"Added Alex school (" in resp.data
    row = db.execute("SELECT * FROM calendars").fetchone()
    assert row["url"].startswith("https://")   # webcal rewritten
    assert row["member_id"] == family["Alex"] and row["color"] is None
    assert db.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] > 0
    # List page hides the secret part of the link
    page = authed_client.get("/admin/calendars").data
    assert b"p01-caldav.icloud.com/\xe2\x80\xa6" in page and b"published/2/abc" not in page


def test_add_with_failing_feed_still_saves_and_shows_error(authed_client, db, family, feeds):
    resp = add(authed_client, "Broken", "https://example.com/missing.ics", family["Alex"])
    assert b"couldn&#39;t be loaded yet" in resp.data
    assert db.execute("SELECT last_error FROM calendars").fetchone()[0].startswith("Calendar not found")
    assert b"not updating" in authed_client.get("/admin/").data


def test_shared_calendar_needs_distinct_color(authed_client, db, family, feeds):
    feeds["https://example.com/family.ics"] = SAMPLE
    # Too close to Alex's red
    resp = add(authed_client, "Family", "https://example.com/family.ics", "shared", "#f01a4a")
    assert b"too close to Alex" in resp.data
    assert db.execute("SELECT COUNT(*) FROM calendars").fetchone()[0] == 0

    resp = add(authed_client, "Family", "https://example.com/family.ics", "shared", "#000075")
    assert b"Added Family" in resp.data
    row = db.execute("SELECT member_id, color FROM calendars").fetchone()
    assert tuple(row) == (None, "#000075")

    # A second shared calendar can't reuse that color either
    resp = add(authed_client, "Holidays", "https://example.com/family.ics", "shared", "#00007a")
    assert b"Family (shared calendar)" in resp.data


def test_member_color_checked_against_shared_calendars(authed_client, db, family, feeds):
    add(authed_client, "Family", "https://example.com/family.ics", "shared", "#000075")
    resp = authed_client.post("/admin/members", data={"name": "Casey", "color": "#00007a"},
                              follow_redirects=True)
    assert b"too close to Family (shared calendar)" in resp.data


def test_validation(authed_client, family, feeds):
    assert b"name is required" in add(authed_client, " ", "https://x/a.ics", family["Alex"]).data
    assert b"starting with https://" in add(authed_client, "X", "ftp://x/a.ics", family["Alex"]).data
    assert b"Choose who" in add(authed_client, "X", "https://x/a.ics", "").data
    assert b"Choose who" in add(authed_client, "X", "https://x/a.ics", "999").data


def test_edit_switch_owner_and_disable(authed_client, db, family, feeds):
    feeds["https://example.com/a.ics"] = SAMPLE
    add(authed_client, "Cal", "https://example.com/a.ics", family["Alex"])
    cid = db.execute("SELECT id FROM calendars").fetchone()[0]

    # Make it shared with its own color, and hide it from the display
    authed_client.post(f"/admin/calendars/{cid}/edit", data={
        "name": "Cal", "url": "https://example.com/a.ics", "owner": "shared",
        "color": "#469990", "enabled": "0"})
    row = db.execute("SELECT member_id, color, enabled FROM calendars").fetchone()
    assert tuple(row) == (None, "#469990", 0)

    # Back to Blair, enabled (hidden "0" + checkbox "1")
    authed_client.post(f"/admin/calendars/{cid}/edit", data={
        "name": "Cal", "url": "https://example.com/a.ics", "owner": str(family["Blair"]),
        "enabled": ["0", "1"]})
    row = db.execute("SELECT member_id, color, enabled FROM calendars").fetchone()
    assert tuple(row) == (family["Blair"], None, 1)


def test_edit_keeps_own_shared_color(authed_client, db, family, feeds):
    add(authed_client, "Family", "https://example.com/family.ics", "shared", "#000075")
    cid = db.execute("SELECT id FROM calendars").fetchone()[0]
    resp = authed_client.post(f"/admin/calendars/{cid}/edit", data={
        "name": "Family!", "url": "https://example.com/family.ics", "owner": "shared",
        "color": "#000075", "enabled": ["0", "1"]}, follow_redirects=True)
    assert b"Saved Family!" in resp.data


def test_changing_url_replaces_events(authed_client, db, family, feeds):
    feeds["https://example.com/a.ics"] = SAMPLE
    add(authed_client, "Cal", "https://example.com/a.ics", family["Alex"])
    cid = db.execute("SELECT id FROM calendars").fetchone()[0]
    authed_client.post(f"/admin/calendars/{cid}/edit", data={
        "name": "Cal", "url": "https://example.com/gone.ics", "owner": str(family["Alex"]),
        "enabled": ["0", "1"]})
    assert db.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] == 0
    assert "not found" in db.execute("SELECT last_error FROM calendars").fetchone()[0]


def test_refresh_and_delete(authed_client, db, family, feeds):
    feeds["https://example.com/a.ics"] = SAMPLE
    add(authed_client, "Cal", "https://example.com/a.ics", family["Alex"])
    cid = db.execute("SELECT id FROM calendars").fetchone()[0]
    assert b"Refreshed Cal" in authed_client.post(f"/admin/calendars/{cid}/refresh",
                                                  follow_redirects=True).data
    assert b"Refreshed 1 calendar." in authed_client.post("/admin/calendars/refresh",
                                                          follow_redirects=True).data
    authed_client.post(f"/admin/calendars/{cid}/delete")
    assert db.execute("SELECT COUNT(*) FROM calendars").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] == 0


def test_test_button_endpoint(authed_client, feeds):
    feeds["https://example.com/a.ics"] = SAMPLE
    ok = authed_client.post("/admin/calendars/test", data={"url": "https://example.com/a.ics"}).json
    assert ok["ok"] and ok["count"] > 0 and len(ok["upcoming"]) <= 5
    bad = authed_client.post("/admin/calendars/test", data={"url": "https://example.com/nope"}).json
    assert not bad["ok"] and "not found" in bad["error"]
    assert not authed_client.post("/admin/calendars/test", data={"url": "nope"}).json["ok"]


def test_deleting_member_keeps_shared_calendars(authed_client, db, family, feeds):
    add(authed_client, "Alex school", "https://example.com/a.ics", family["Alex"])
    add(authed_client, "Family", "https://example.com/family.ics", "shared", "#000075")
    page = authed_client.get(f"/admin/members/{family['Alex']}/delete").data
    assert b"Alex school" in page and b"Family" not in page.split(b"This will also")[1].split(b"</ul>")[0]
    authed_client.post(f"/admin/members/{family['Alex']}/delete")
    assert [r[0] for r in db.execute("SELECT name FROM calendars")] == ["Family"]
