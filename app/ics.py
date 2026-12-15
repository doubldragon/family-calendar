"""Fetch ICS feeds, expand recurring events, and cache them in SQLite.

All times are converted to the Pi's local time zone and stored as naive ISO strings:
  timed event:   start "2026-12-07T15:30", end "2026-12-07T16:30"
  all-day event: start "2026-12-07", end "2026-12-08" (end is exclusive, as in ICS)
"""

import logging
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

import icalendar
import recurring_ical_events
import requests

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 20
MAX_BYTES = 15 * 1024 * 1024
USER_AGENT = "family-calendar/1.0"


class FetchError(Exception):
    """A problem with a feed, with a message suitable for showing to the user."""


# --- URLs ----------------------------------------------------------------------

def normalize_url(url: str) -> str | None:
    """Clean up a pasted feed link. webcal:// becomes https://. Returns None if unusable."""
    url = (url or "").strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return url


def display_url(url: str) -> str:
    """Short form for lists. Feed links often contain secrets, so hide the path."""
    return urlparse(url).netloc + "/…"


def _hint(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "google.com" in host:
        return (" For Google, use Settings → your calendar → Integrate calendar → "
                "“Secret address in iCal format”.")
    if "icloud.com" in host:
        return (" For iCloud, make the calendar Public in the Calendar app's sharing settings "
                "and copy that link.")
    return ""


# --- Fetching and parsing --------------------------------------------------------

def fetch(url: str) -> bytes:
    try:
        resp = requests.get(url, timeout=TIMEOUT_SECONDS, stream=True,
                            headers={"User-Agent": USER_AGENT, "Accept": "text/calendar, */*"})
    except requests.Timeout:
        raise FetchError("The calendar server took too long to respond.")
    except requests.exceptions.SSLError:
        raise FetchError("Couldn't make a secure (https) connection to the calendar server. "
                         "Check the link, or the Pi's date and time.")
    except requests.RequestException as exc:
        raise FetchError(f"Couldn't reach the calendar server ({type(exc).__name__}).")

    with resp:
        if resp.status_code == 404:
            raise FetchError("Calendar not found (404). The link may be wrong or no longer shared." + _hint(url))
        if resp.status_code in (401, 403):
            raise FetchError(f"Access denied ({resp.status_code}). The link may be private or expired." + _hint(url))
        if resp.status_code >= 400:
            raise FetchError(f"The calendar server returned an error ({resp.status_code}).")

        chunks, size = [], 0
        for chunk in resp.iter_content(64 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                raise FetchError("That calendar is too large (over 15 MB).")
            chunks.append(chunk)
    data = b"".join(chunks)
    if b"BEGIN:VCALENDAR" not in data[:4096]:
        if b"<html" in data[:4096].lower() or b"<!doctype" in data[:4096].lower():
            raise FetchError("That link opened a web page, not a calendar file." + _hint(url))
        raise FetchError("That link didn't return a calendar (ICS) file." + _hint(url))
    return data


def fetch_window(today: date) -> tuple[date, date]:
    """Events cached: start of last month through the end of the month after next."""
    first = today.replace(day=1)
    start = (first - timedelta(days=1)).replace(day=1)
    end = first
    for _ in range(3):
        end = (end + timedelta(days=32)).replace(day=1)
    return start, end


def _to_local(value, tz) -> datetime:
    """Aware datetimes -> local naive; floating (naive) times are already local."""
    if value.tzinfo is None:
        return value
    return value.astimezone(tz).replace(tzinfo=None)


def parse_events(data: bytes, start: date, end: date, tz=None) -> list[dict]:
    """Expand events overlapping [start, end). tz=None means the system's local zone."""
    try:
        cal = icalendar.Calendar.from_ical(data)
    except Exception as exc:  # noqa: BLE001 - library raises various types
        raise FetchError(f"The calendar file couldn't be read ({exc}).")

    try:
        occurrences = recurring_ical_events.of(cal, skip_bad_series=True).between(start, end)
    except Exception as exc:  # noqa: BLE001
        raise FetchError(f"The calendar's repeating events couldn't be read ({exc}).")

    local_tz = tz or datetime.now(timezone.utc).astimezone().tzinfo
    events = []
    for ev in occurrences:
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        dtstart = ev.get("DTSTART")
        if dtstart is None:
            continue
        s = dtstart.dt
        dtend = ev.get("DTEND")
        if dtend is not None:
            e = dtend.dt
        elif ev.get("DURATION") is not None:
            e = s + ev.get("DURATION").dt
        else:
            e = s + timedelta(days=1) if not isinstance(s, datetime) else s

        summary = str(ev.get("SUMMARY", "")).strip() or "(No title)"
        uid = str(ev.get("UID", ""))

        if isinstance(s, datetime):
            s_local = _to_local(s, local_tz)
            e_local = _to_local(e, local_tz) if isinstance(e, datetime) else s_local
            events.append({"uid": uid, "summary": summary, "all_day": False,
                           "start": s_local.isoformat(timespec="minutes"),
                           "end": max(e_local, s_local).isoformat(timespec="minutes")})
        else:
            if isinstance(e, datetime):
                e = e.date()
            if e <= s:
                e = s + timedelta(days=1)
            events.append({"uid": uid, "summary": summary, "all_day": True,
                           "start": s.isoformat(), "end": e.isoformat()})

    events.sort(key=lambda x: (x["start"], not x["all_day"], x["summary"]))
    return events


# --- Cache -----------------------------------------------------------------------

def refresh_calendar(conn, calendar_id: int, url: str, today: date, tz=None):
    """Fetch one calendar and replace its cached events. Returns (event count, error or None).

    On failure the previously cached events are kept, so the display doesn't go blank
    because of a temporary network problem.
    """
    try:
        start, end = fetch_window(today)
        events = parse_events(fetch(url), start, end, tz)
    except FetchError as exc:
        with conn:
            conn.execute("UPDATE calendars SET last_error = ? WHERE id = ?", (str(exc), calendar_id))
        return None, str(exc)

    store_events(conn, calendar_id, events)
    return len(events), None


def store_events(conn, calendar_id: int, events: list[dict]):
    """Replace a calendar's cached events and mark it as successfully updated."""
    with conn:
        conn.execute("DELETE FROM events_cache WHERE calendar_id = ?", (calendar_id,))
        conn.executemany(
            "INSERT INTO events_cache (calendar_id, uid, start, end, all_day, summary) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(calendar_id, e["uid"], e["start"], e["end"], int(e["all_day"]), e["summary"])
             for e in events],
        )
        conn.execute(
            "UPDATE calendars SET last_fetched = ?, last_error = NULL WHERE id = ?",
            (datetime.now().isoformat(timespec="seconds"), calendar_id),
        )


def refresh_all(conn, today: date, tz=None) -> dict:
    """Refresh every enabled calendar. Returns {calendar id: error or None}."""
    results = {}
    rows = conn.execute("SELECT id, name, url FROM calendars WHERE enabled = 1").fetchall()
    for row in rows:
        count, error = refresh_calendar(conn, row["id"], row["url"], today, tz)
        results[row["id"]] = error
        if error:
            log.warning("Calendar %r failed: %s", row["name"], error)
        else:
            log.info("Calendar %r: %d events", row["name"], count)
    return results
