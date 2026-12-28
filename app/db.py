"""SQLite connection handling and numbered schema migrations.

The schema version is stored in SQLite's built-in `PRAGMA user_version`.
To change the schema, append a new SQL string to MIGRATIONS; never edit old ones.
"""

import sqlite3

from flask import current_app, g

MIGRATIONS = [
    # 1: initial schema
    """
    CREATE TABLE members (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,
        color       TEXT NOT NULL,              -- '#rrggbb'
        sort_order  INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE calendars (
        id            INTEGER PRIMARY KEY,
        name          TEXT NOT NULL,
        url           TEXT NOT NULL,
        member_id     INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        enabled       INTEGER NOT NULL DEFAULT 1,
        last_fetched  TEXT,                     -- ISO timestamp
        last_error    TEXT
    );

    CREATE TABLE events_cache (
        id           INTEGER PRIMARY KEY,
        calendar_id  INTEGER NOT NULL REFERENCES calendars(id) ON DELETE CASCADE,
        uid          TEXT,
        start        TEXT NOT NULL,             -- ISO date or datetime
        end          TEXT,
        all_day      INTEGER NOT NULL DEFAULT 0,
        summary      TEXT
    );
    CREATE INDEX idx_events_start ON events_cache(start);

    CREATE TABLE chores (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,
        cyclical    INTEGER NOT NULL DEFAULT 0,
        weekdays    TEXT,                       -- cyclical only: CSV of 0-6, Monday = 0
        start_date  TEXT,                       -- cyclical only: rotation anchor (ISO date)
        active      INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE chore_dates (                  -- non-cyclical only
        chore_id  INTEGER NOT NULL REFERENCES chores(id) ON DELETE CASCADE,
        date      TEXT NOT NULL,                -- ISO date
        PRIMARY KEY (chore_id, date)
    );

    CREATE TABLE chore_assignees (
        chore_id   INTEGER NOT NULL REFERENCES chores(id) ON DELETE CASCADE,
        member_id  INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        position   INTEGER NOT NULL,            -- rotation order
        PRIMARY KEY (chore_id, member_id)
    );

    CREATE TABLE settings (
        key    TEXT PRIMARY KEY,
        value  TEXT
    );
    """,
    # 2: specific-date chores are one entry per date; rotating chores get a "next up" offset
    """
    ALTER TABLE chores ADD COLUMN date TEXT;              -- non-cyclical only: ISO date
    ALTER TABLE chores ADD COLUMN rotation_offset INTEGER NOT NULL DEFAULT 0;
    DROP TABLE chore_dates;
    """,
    # 3: shared calendars (no member, own color). SQLite can't relax NOT NULL in place,
    #    so the table is rebuilt. migrate() turns foreign keys off while this runs.
    """
    CREATE TABLE calendars_new (
        id            INTEGER PRIMARY KEY,
        name          TEXT NOT NULL,
        url           TEXT NOT NULL,
        member_id     INTEGER REFERENCES members(id) ON DELETE CASCADE,  -- NULL = shared
        color         TEXT,                     -- shared calendars only: '#rrggbb'
        enabled       INTEGER NOT NULL DEFAULT 1,
        last_fetched  TEXT,                     -- ISO timestamp of last successful fetch
        last_error    TEXT,
        CHECK (member_id IS NOT NULL OR color IS NOT NULL)
    );
    INSERT INTO calendars_new (id, name, url, member_id, enabled, last_fetched, last_error)
        SELECT id, name, url, member_id, enabled, last_fetched, last_error FROM calendars;
    DROP TABLE calendars;
    ALTER TABLE calendars_new RENAME TO calendars;
    """,
    # 4: photo slideshow from shared albums (iCloud / Google Photos)
    """
    CREATE TABLE photo_albums (
        id              INTEGER PRIMARY KEY,
        name            TEXT NOT NULL,
        url             TEXT NOT NULL,
        provider        TEXT NOT NULL,          -- 'icloud' | 'google'
        enabled         INTEGER NOT NULL DEFAULT 1,
        last_fetched    TEXT,                   -- ISO timestamp of last successful listing
        last_error      TEXT,
        remote_count    INTEGER NOT NULL DEFAULT 0,   -- photos in the album (capped)
        skipped_videos  INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE photos (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,   -- never reused: /photos/<id>.jpg is cached
        album_id   INTEGER NOT NULL REFERENCES photo_albums(id) ON DELETE CASCADE,
        remote_id  TEXT NOT NULL,
        filename   TEXT NOT NULL,               -- under <data dir>/photos/<album_id>/
        width      INTEGER,
        height     INTEGER,
        taken_at   TEXT,
        UNIQUE (album_id, remote_id)
    );
    """,
    # 5: photos are fetched on demand. Rows list every photo in an album; filename is set
    #    only while the photo is in the small local cache.
    """
    ALTER TABLE photo_albums ADD COLUMN server TEXT;   -- iCloud: base URL of the album's server
    CREATE TABLE photos_new (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,   -- never reused: /photos/<id>.jpg is cached
        album_id   INTEGER NOT NULL REFERENCES photo_albums(id) ON DELETE CASCADE,
        remote_id  TEXT NOT NULL,
        key        TEXT NOT NULL DEFAULT '',            -- iCloud: version checksum; Google: image URL
        filename   TEXT,                                -- NULL unless cached under <data dir>/photos/<album_id>/
        width      INTEGER,
        height     INTEGER,
        taken_at   TEXT,
        last_used  TEXT,                                -- when the display last asked for it
        UNIQUE (album_id, remote_id)
    );
    INSERT INTO photos_new (id, album_id, remote_id, filename, width, height, taken_at)
        SELECT id, album_id, remote_id, filename, width, height, taken_at FROM photos;
    DROP TABLE photos;
    ALTER TABLE photos_new RENAME TO photos;
    """,
    # 6: member birthdays (shown on the calendar; the header greets them on the day)
    """
    ALTER TABLE members ADD COLUMN birthday TEXT;          -- ISO date of birth, or NULL
    """,
    # 7: chores checked off on the /chores page. A row exists only while the box is checked.
    """
    CREATE TABLE chore_completions (
        chore_id      INTEGER NOT NULL REFERENCES chores(id) ON DELETE CASCADE,
        member_id     INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
        date          TEXT NOT NULL,            -- ISO date the chore was for
        completed_at  TEXT NOT NULL,            -- ISO timestamp
        PRIMARY KEY (chore_id, member_id, date)
    );
    """,
    # 8: chore history: who had which chore each day, done or not. No foreign keys, and names are
    #    copied in, so history outlives deleted chores and members. For the same reason `chores`
    #    and `members` are rebuilt with AUTOINCREMENT: a reused id would inherit old history.
    """
    CREATE TABLE chore_history (
        date          TEXT NOT NULL,            -- ISO date the chore was for
        chore_id      INTEGER NOT NULL,
        member_id     INTEGER NOT NULL,
        chore_name    TEXT NOT NULL,            -- names at the time
        member_name   TEXT NOT NULL,
        completed_at  TEXT,                     -- ISO timestamp; NULL = missed (added overnight)
        PRIMARY KEY (date, chore_id, member_id)
    );
    INSERT INTO chore_history (date, chore_id, member_id, chore_name, member_name, completed_at)
        SELECT cc.date, cc.chore_id, cc.member_id, c.name, m.name, cc.completed_at
        FROM chore_completions cc
        JOIN chores c ON c.id = cc.chore_id JOIN members m ON m.id = cc.member_id;
    DROP TABLE chore_completions;

    -- Missed chores are known from the start date on; before that there are only completed ones.
    INSERT INTO settings (key, value) VALUES
        ('chore_history_start', date('now', 'localtime')),
        ('chore_history_through', date('now', 'localtime', '-1 day'));   -- last day recorded

    CREATE TABLE members_new (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        color       TEXT NOT NULL,              -- '#rrggbb'
        sort_order  INTEGER NOT NULL DEFAULT 0,
        birthday    TEXT                        -- ISO date of birth, or NULL
    );
    INSERT INTO members_new (id, name, color, sort_order, birthday)
        SELECT id, name, color, sort_order, birthday FROM members;
    DROP TABLE members;
    ALTER TABLE members_new RENAME TO members;

    CREATE TABLE chores_new (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        name             TEXT NOT NULL,
        cyclical         INTEGER NOT NULL DEFAULT 0,
        weekdays         TEXT,                  -- cyclical only: CSV of 0-6, Monday = 0
        start_date       TEXT,                  -- cyclical only: rotation anchor (ISO date)
        rotation_offset  INTEGER NOT NULL DEFAULT 0,
        date             TEXT,                  -- non-cyclical only: ISO date
        active           INTEGER NOT NULL DEFAULT 1
    );
    INSERT INTO chores_new (id, name, cyclical, weekdays, start_date, rotation_offset, date, active)
        SELECT id, name, cyclical, weekdays, start_date, rotation_offset, date, active FROM chores;
    DROP TABLE chores;
    ALTER TABLE chores_new RENAME TO chores;
    """,
    # 9: vacations: screen off, chores paused (admin Calendars page)
    """
    CREATE TABLE vacations (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        start_date  TEXT NOT NULL,              -- first day (ISO date)
        end_date    TEXT NOT NULL               -- last day, inclusive
    );
    """,
    # 10: one shared color (Members page) for shared calendars, shared chores and vacations.
    #     It starts as the first shared calendar's color; calendars lose their own color.
    """
    INSERT INTO settings (key, value)
        SELECT 'shared_color', color FROM calendars WHERE member_id IS NULL AND color IS NOT NULL
        ORDER BY enabled DESC, name COLLATE NOCASE LIMIT 1;
    CREATE TABLE calendars_new (
        id            INTEGER PRIMARY KEY,
        name          TEXT NOT NULL,
        url           TEXT NOT NULL,
        member_id     INTEGER REFERENCES members(id) ON DELETE CASCADE,  -- NULL = shared
        enabled       INTEGER NOT NULL DEFAULT 1,
        last_fetched  TEXT,                     -- ISO timestamp of last successful fetch
        last_error    TEXT
    );
    INSERT INTO calendars_new (id, name, url, member_id, enabled, last_fetched, last_error)
        SELECT id, name, url, member_id, enabled, last_fetched, last_error FROM calendars;
    DROP TABLE calendars;
    ALTER TABLE calendars_new RENAME TO calendars;
    """,
    # 11: each member's own PIN (hashed; NULL = not chosen yet)
    """
    ALTER TABLE members ADD COLUMN pin_hash TEXT;
    """,
    # 12: admin members: their own PIN gives the admin view of members' pages (they always have a PIN)
    """
    ALTER TABLE members ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0;
    """,
    # 13: which members' chore stats the wall display shows (when it shows them at all)
    """
    ALTER TABLE members ADD COLUMN stats_on_display INTEGER NOT NULL DEFAULT 1;
    """,
    # 14: members' pictures. In their own table so listing members doesn't load them;
    # members.avatar is new for every upload (it's in the picture's address), NULL for none
    """
    ALTER TABLE members ADD COLUMN avatar TEXT;
    CREATE TABLE avatars (
        member_id INTEGER PRIMARY KEY REFERENCES members(id) ON DELETE CASCADE,
        image     BLOB NOT NULL
    );
    """,
]


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, detect_types=0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    """Apply any pending migrations. Returns the resulting schema version.

    Foreign keys are off while migrating so table rebuilds don't cascade-delete
    child rows; integrity is checked before re-enabling them.
    """
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version >= len(MIGRATIONS):
        return version
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        for number, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;")
            version = number
        problems = conn.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise RuntimeError(f"Foreign key problems after migration: {problems[:5]}")
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return version


def get_db() -> sqlite3.Connection:
    """Connection for the current request (opened on first use)."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app):
    with connect(app.config["DATABASE"]) as conn:
        migrate(conn)
    app.teardown_appcontext(close_db)
