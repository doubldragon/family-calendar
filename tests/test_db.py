from app import db


def test_migrate_creates_schema(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    assert db.migrate(conn) == len(db.MIGRATIONS)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"members", "calendars", "events_cache", "chores",
            "chore_assignees", "settings"} <= tables
    assert "chore_dates" not in tables  # dropped in migration 2


def test_migrate_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    assert db.migrate(conn) == len(db.MIGRATIONS)


def test_foreign_keys_cascade(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    conn.execute("INSERT INTO members (id, name, color) VALUES (1, 'A', '#ff0000')")
    conn.execute("INSERT INTO calendars (name, url, member_id) VALUES ('c', 'u', 1)")
    conn.execute("DELETE FROM members WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) FROM calendars").fetchone()[0] == 0


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json == {"status": "ok", "schema_version": len(db.MIGRATIONS)}


def test_upgrade_from_v1_keeps_data(tmp_path):
    """A database created by an older version upgrades in place."""
    conn = db.connect(tmp_path / "t.db")
    with conn:
        conn.executescript(db.MIGRATIONS[0])
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO members (name, color) VALUES ('Alex', '#ff0000')")
        conn.execute("INSERT INTO chores (name, cyclical) VALUES ('Dishes', 1)")
    assert db.migrate(conn) == len(db.MIGRATIONS)
    assert conn.execute("SELECT name FROM members").fetchone()[0] == "Alex"
    row = conn.execute("SELECT name, date, rotation_offset FROM chores").fetchone()
    assert tuple(row) == ("Dishes", None, 0)


def test_calendar_rebuild_migration_keeps_events(tmp_path):
    """Migration 3 rebuilds `calendars`; cached events must not be cascade-deleted."""
    conn = db.connect(tmp_path / "t.db")
    with conn:
        conn.executescript(db.MIGRATIONS[0])
        conn.executescript(db.MIGRATIONS[1])
        conn.execute("PRAGMA user_version = 2")
        conn.execute("INSERT INTO members (id, name, color) VALUES (1, 'Alex', '#ff0000')")
        conn.execute("INSERT INTO calendars (id, name, url, member_id) VALUES (1, 'C', 'u', 1)")
        conn.execute("INSERT INTO events_cache (calendar_id, start, summary) VALUES (1, '2026-12-01', 'E')")
    db.migrate(conn)
    assert conn.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    # Shared calendars (no member) are allowed now, but need a color
    conn.execute("INSERT INTO calendars (name, url, color) VALUES ('Fam', 'u', '#000075')")
    import sqlite3, pytest
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO calendars (name, url) VALUES ('Bad', 'u')")
    # Cascades still work after the rebuild
    conn.execute("DELETE FROM calendars WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] == 0
