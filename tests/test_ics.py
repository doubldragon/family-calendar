"""ICS fetching and parsing (app/ics.py)."""

from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

from app import ics
from app.db import connect, migrate

SAMPLE = (Path(__file__).parent / "fixtures" / "sample.ics").read_bytes()
CHICAGO = ZoneInfo("America/Chicago")
TODAY = date(2026, 12, 2)


def parse(data=SAMPLE, tz=CHICAGO):
    start, end = ics.fetch_window(TODAY)
    return ics.parse_events(data, start, end, tz)


def by_summary(events, summary):
    return [e for e in events if e["summary"] == summary]


# --- URLs ---

@pytest.mark.parametrize("raw, expected", [
    ("webcal://p01-caldav.icloud.com/published/2/abc", "https://p01-caldav.icloud.com/published/2/abc"),
    ("WEBCAL://example.com/x.ics", "https://example.com/x.ics"),
    ("  https://calendar.google.com/calendar/ical/x/basic.ics ", "https://calendar.google.com/calendar/ical/x/basic.ics"),
    ("ftp://example.com/x.ics", None),
    ("not a url", None),
    ("", None),
])
def test_normalize_url(raw, expected):
    assert ics.normalize_url(raw) == expected


def test_display_url_hides_secret_path():
    assert ics.display_url("https://calendar.google.com/calendar/ical/secret123/basic.ics") == "calendar.google.com/…"


def test_fetch_window_covers_last_month_to_month_after_next():
    assert ics.fetch_window(date(2026, 12, 2)) == (date(2026, 11, 1), date(2027, 3, 1))
    assert ics.fetch_window(date(2027, 1, 31)) == (date(2026, 12, 1), date(2027, 4, 1))


# --- Parsing ---

def test_recurring_event_expands_with_exdate_and_moved_instance():
    piano = [e["start"] for e in parse() if e["summary"].startswith("Piano")]
    assert "2026-12-07T16:00" in piano
    assert not any(s.startswith("2026-12-14") for s in piano)      # EXDATE
    assert "2026-12-21T17:00" in piano                              # moved instance
    assert "2026-12-21T16:00" not in piano
    assert not any(s >= "2027-02-01" for s in piano)                # UNTIL respected


def test_timezones_convert_to_local():
    events = parse()
    assert by_summary(events, "Dentist")[0]["start"] == "2026-12-03T09:00"     # 15:00 UTC
    assert by_summary(events, "Movie night")[0]["start"] == "2026-12-05T19:00"  # floating: as-is
    # Same feed viewed from New York shifts the UTC event, not the floating one
    ny = parse(tz=ZoneInfo("America/New_York"))
    assert by_summary(ny, "Dentist")[0]["start"] == "2026-12-03T10:00"
    assert by_summary(ny, "Movie night")[0]["start"] == "2026-12-05T19:00"


def test_all_day_events():
    events = parse()
    ski = by_summary(events, "Ski trip")[0]
    assert (ski["start"], ski["end"], ski["all_day"]) == ("2026-12-26", "2026-12-29", True)
    no_school = by_summary(events, "No school")[0]  # no DTEND -> one day
    assert (no_school["start"], no_school["end"]) == ("2026-12-18", "2026-12-19")


def test_duration_cancelled_untitled_and_out_of_window():
    events = parse()
    assert by_summary(events, "Soccer")[0]["end"] == "2026-12-06T10:30"
    assert by_summary(events, "Cancelled party") == []
    assert len(by_summary(events, "(No title)")) == 1
    assert by_summary(events, "Long ago") == []


def test_events_sorted_by_start():
    starts = [e["start"] for e in parse()]
    assert starts == sorted(starts)


def test_garbage_raises_fetch_error():
    with pytest.raises(ics.FetchError):
        parse(b"BEGIN:VCALENDAR\nthis is not valid\x00")


# --- Fetching ---

class FakeResponse:
    def __init__(self, status=200, body=b""):
        self.status_code = status
        self._body = body

    def iter_content(self, size):
        for i in range(0, len(self._body), size):
            yield self._body[i:i + size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def fake_get(monkeypatch):
    def install(response=None, exc=None):
        def get(url, **kwargs):
            if exc:
                raise exc
            return response
        monkeypatch.setattr(ics.requests, "get", get)
    return install


def test_fetch_ok(fake_get):
    fake_get(FakeResponse(200, SAMPLE))
    assert ics.fetch("https://example.com/a.ics") == SAMPLE


@pytest.mark.parametrize("status, body, message", [
    (404, b"", "not found"),
    (403, b"", "Access denied"),
    (500, b"", r"error \(500\)"),
    (200, b"<!DOCTYPE html><html>Sign in</html>", "web page"),
    (200, b"hello", "didn't return a calendar"),
])
def test_fetch_errors(fake_get, status, body, message):
    fake_get(FakeResponse(status, body))
    with pytest.raises(ics.FetchError, match=message):
        ics.fetch("https://example.com/a.ics")


def test_fetch_errors_include_provider_hints(fake_get):
    fake_get(FakeResponse(404))
    with pytest.raises(ics.FetchError, match="Secret address in iCal format"):
        ics.fetch("https://calendar.google.com/calendar/ical/x/basic.ics")
    with pytest.raises(ics.FetchError, match="Public Calendar|Public"):
        ics.fetch("https://p01-caldav.icloud.com/published/2/x")


def test_fetch_network_failures(fake_get):
    fake_get(exc=requests.Timeout())
    with pytest.raises(ics.FetchError, match="too long"):
        ics.fetch("https://example.com/a.ics")
    fake_get(exc=requests.exceptions.SSLError())
    with pytest.raises(ics.FetchError, match="secure"):
        ics.fetch("https://example.com/a.ics")
    fake_get(exc=requests.ConnectionError())
    with pytest.raises(ics.FetchError, match="Couldn't reach"):
        ics.fetch("https://example.com/a.ics")


def test_fetch_rejects_huge_feed(fake_get, monkeypatch):
    monkeypatch.setattr(ics, "MAX_BYTES", 100)
    fake_get(FakeResponse(200, b"BEGIN:VCALENDAR" + b"x" * 200))
    with pytest.raises(ics.FetchError, match="too large"):
        ics.fetch("https://example.com/a.ics")


# --- Cache ---

@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    migrate(c)
    c.execute("INSERT INTO members (id, name, color) VALUES (1, 'Alex', '#e6194b')")
    c.execute("INSERT INTO calendars (id, name, url, member_id) VALUES (1, 'Cal', 'https://x/a.ics', 1)")
    c.commit()
    return c


def test_refresh_stores_events_and_keeps_them_on_failure(conn, fake_get):
    fake_get(FakeResponse(200, SAMPLE))
    count, error = ics.refresh_calendar(conn, 1, "https://x/a.ics", TODAY, CHICAGO)
    assert error is None and count == len(parse())
    assert conn.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] == count
    fetched = conn.execute("SELECT last_fetched FROM calendars").fetchone()[0]
    assert fetched

    fake_get(FakeResponse(500))
    count2, error2 = ics.refresh_calendar(conn, 1, "https://x/a.ics", TODAY, CHICAGO)
    assert count2 is None and "500" in error2
    # Old events stay, error recorded, last successful fetch time unchanged
    assert conn.execute("SELECT COUNT(*) FROM events_cache").fetchone()[0] == count
    row = conn.execute("SELECT last_fetched, last_error FROM calendars").fetchone()
    assert row["last_fetched"] == fetched and "500" in row["last_error"]

    # Recovery clears the error
    fake_get(FakeResponse(200, SAMPLE))
    ics.refresh_calendar(conn, 1, "https://x/a.ics", TODAY, CHICAGO)
    assert conn.execute("SELECT last_error FROM calendars").fetchone()[0] is None


def test_refresh_all_skips_disabled(conn, fake_get):
    conn.execute("INSERT INTO calendars (id, name, url, color, enabled) VALUES (2, 'Off', 'https://x/b', '#000075', 0)")
    conn.commit()
    fake_get(FakeResponse(200, SAMPLE))
    assert ics.refresh_all(conn, TODAY, CHICAGO) == {1: None}
