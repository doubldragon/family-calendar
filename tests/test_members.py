import pytest

from app.db import connect


def add(client, name, color):
    return client.post("/admin/members", data={"name": name, "color": color},
                       follow_redirects=True)


@pytest.fixture
def db(app):
    conn = connect(app.config["DATABASE"])
    yield conn
    conn.close()


def names(db):
    return [r["name"] for r in db.execute("SELECT name FROM members ORDER BY sort_order")]


def test_members_page_requires_pin(client):
    assert client.get("/admin/members").status_code == 302


def test_add_member(authed_client, db):
    resp = add(authed_client, "  Alex   Smith ", "#E6194B")
    assert b"Added Alex Smith" in resp.data
    row = db.execute("SELECT name, color FROM members").fetchone()
    assert (row["name"], row["color"]) == ("Alex Smith", "#e6194b")


def test_add_rejects_similar_color(authed_client, db):
    add(authed_client, "Alex", "#ff0000")
    resp = add(authed_client, "Blair", "#f00a0a")
    assert b"too close to Alex" in resp.data
    assert names(db) == ["Alex"]
    # The rejected name is kept in the form so it doesn't have to be retyped
    assert b'value="Blair"' in resp.data


def test_add_rejects_duplicate_name_and_bad_input(authed_client, db):
    add(authed_client, "Alex", "#ff0000")
    assert b"already a member named" in add(authed_client, "alex", "#0000ff").data
    assert b"Name is required" in add(authed_client, "   ", "#0000ff").data
    assert b"Pick a color" in add(authed_client, "Blair", "blue").data
    assert b"40 characters" in add(authed_client, "x" * 41, "#0000ff").data
    assert names(db) == ["Alex"]


def test_page_suggests_a_distinct_color(authed_client):
    add(authed_client, "Alex", "#e6194b")
    page = authed_client.get("/admin/members").data
    assert b'value="#e6194b" class="color-input"' not in page


def test_edit_member(authed_client, db):
    add(authed_client, "Alex", "#ff0000")
    add(authed_client, "Blair", "#0000ff")
    alex_id = db.execute("SELECT id FROM members WHERE name='Alex'").fetchone()[0]

    # Keeping your own color is fine (not compared against yourself)
    resp = authed_client.post(f"/admin/members/{alex_id}/edit",
                              data={"name": "Alexis", "color": "#ff0000"}, follow_redirects=True)
    assert b"Saved Alexis" in resp.data

    # Moving close to someone else's color is not
    resp = authed_client.post(f"/admin/members/{alex_id}/edit",
                              data={"name": "Alexis", "color": "#0505f5"}, follow_redirects=True)
    assert b"too close to Blair" in resp.data
    assert db.execute("SELECT color FROM members WHERE id=?", (alex_id,)).fetchone()[0] == "#ff0000"


def test_edit_missing_member_404(authed_client):
    assert authed_client.get("/admin/members/999/edit").status_code == 404


def test_reorder(authed_client, db):
    for name, color in [("A", "#e6194b"), ("B", "#3cb44b"), ("C", "#4363d8")]:
        add(authed_client, name, color)
    c_id = db.execute("SELECT id FROM members WHERE name='C'").fetchone()[0]
    authed_client.post(f"/admin/members/{c_id}/move", data={"direction": "up"})
    assert names(db) == ["A", "C", "B"]
    authed_client.post(f"/admin/members/{c_id}/move", data={"direction": "up"})
    authed_client.post(f"/admin/members/{c_id}/move", data={"direction": "up"})  # already first
    assert names(db) == ["C", "A", "B"]


def test_delete_confirmation_and_cascade(authed_client, db):
    add(authed_client, "Alex", "#e6194b")
    add(authed_client, "Blair", "#3cb44b")
    alex, blair = (r[0] for r in db.execute("SELECT id FROM members ORDER BY sort_order"))

    db.execute("INSERT INTO calendars (name, url, member_id) VALUES ('Alex school', 'u', ?)", (alex,))
    db.execute("INSERT INTO chores (id, name, cyclical) VALUES (1, 'Dishes', 1), (2, 'Piano', 0)")
    db.executemany("INSERT INTO chore_assignees (chore_id, member_id, position) VALUES (?, ?, ?)",
                   [(1, alex, 0), (1, blair, 1), (2, alex, 0)])
    db.commit()

    page = authed_client.get(f"/admin/members/{alex}/delete").data
    assert b"Alex school" in page
    assert b"Remove them from: <strong>Dishes" in page
    assert b"nobody else assigned: <strong>Piano" in page

    authed_client.post(f"/admin/members/{alex}/delete")
    assert names(db) == ["Blair"]
    assert db.execute("SELECT COUNT(*) FROM calendars").fetchone()[0] == 0
    assert [r[0] for r in db.execute("SELECT name FROM chores")] == ["Dishes"]
    # Blair is now first in the Dishes rotation
    rows = db.execute("SELECT member_id, position FROM chore_assignees").fetchall()
    assert [tuple(r) for r in rows] == [(blair, 0)]


def test_delete_member_with_nothing(authed_client, db):
    add(authed_client, "Alex", "#e6194b")
    alex = db.execute("SELECT id FROM members").fetchone()[0]
    assert b"no calendars or chores" in authed_client.get(f"/admin/members/{alex}/delete").data


# --- Birthdays -------------------------------------------------------------------

def test_add_and_edit_birthday(authed_client, db):
    resp = authed_client.post("/admin/members", data={"name": "Alex", "color": "#ff0000", "birthday": "2014-03-04"},
                              follow_redirects=True)
    assert b"Added Alex" in resp.data and "🎂 Mar 4, 2014".encode() in resp.data
    alex_id, birthday = db.execute("SELECT id, birthday FROM members").fetchone()
    assert birthday == "2014-03-04"
    assert b'value="2014-03-04"' in authed_client.get(f"/admin/members/{alex_id}/edit").data

    # Clearing it is allowed (it's optional)
    authed_client.post(f"/admin/members/{alex_id}/edit", data={"name": "Alex", "color": "#ff0000", "birthday": ""})
    assert db.execute("SELECT birthday FROM members").fetchone()[0] is None


def test_birthday_validation(authed_client, db):
    resp = authed_client.post("/admin/members", data={"name": "Alex", "color": "#ff0000", "birthday": "2999-01-01"},
                              follow_redirects=True)
    assert b"in the future" in resp.data and b'value="Alex"' in resp.data
    resp = authed_client.post("/admin/members", data={"name": "Alex", "color": "#ff0000", "birthday": "2014-02-30"},
                              follow_redirects=True)
    assert b"isn&#39;t a valid date" in resp.data
    assert names(db) == []
