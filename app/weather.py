"""Weather from Open-Meteo (free, no API key).

The location is chosen on the admin Weather page and stored in the settings table
(key "weather_location"). The latest forecast is cached there too ("weather_cache")
so the display survives restarts and network outages, showing the last good data.
"""

import json
import logging
from datetime import datetime, timedelta

import requests

log = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_SECONDS = 15
USER_AGENT = "family-calendar/1.0"
REFRESH_MINUTES = 30
STALE_AFTER = timedelta(minutes=90)   # older than this: show "as of <time>"
TOO_OLD = timedelta(hours=12)         # older than this: hide rather than mislead

# WMO weather codes -> (label, icon name). Icons are drawn in display.js.
CONDITIONS = {
    0: ("Clear", "clear"), 1: ("Mostly clear", "partly"), 2: ("Partly cloudy", "partly"),
    3: ("Cloudy", "cloudy"), 45: ("Fog", "fog"), 48: ("Freezing fog", "fog"),
    51: ("Light drizzle", "rain"), 53: ("Drizzle", "rain"), 55: ("Heavy drizzle", "rain"),
    56: ("Freezing drizzle", "rain"), 57: ("Freezing drizzle", "rain"),
    61: ("Light rain", "rain"), 63: ("Rain", "rain"), 65: ("Heavy rain", "rain"),
    66: ("Freezing rain", "rain"), 67: ("Freezing rain", "rain"),
    71: ("Light snow", "snow"), 73: ("Snow", "snow"), 75: ("Heavy snow", "snow"), 77: ("Snow grains", "snow"),
    80: ("Rain showers", "rain"), 81: ("Rain showers", "rain"), 82: ("Heavy showers", "rain"),
    85: ("Snow showers", "snow"), 86: ("Heavy snow showers", "snow"),
    95: ("Thunderstorms", "thunder"), 96: ("Thunderstorms, hail", "thunder"), 99: ("Thunderstorms, hail", "thunder"),
}


class WeatherError(Exception):
    """A problem talking to Open-Meteo, with a message suitable for the admin page."""


def _get(url, params):
    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as exc:
        raise WeatherError(f"Couldn't reach the weather service ({type(exc).__name__}).")
    if resp.status_code != 200:
        raise WeatherError(f"The weather service returned an error ({resp.status_code}).")
    try:
        return resp.json()
    except ValueError:
        raise WeatherError("The weather service sent an unreadable reply.")


# --- Places ----------------------------------------------------------------------

def search_places(query: str, count: int = 8) -> list[dict]:
    """City name or postal code -> [{label, name, latitude, longitude}]."""
    query = " ".join((query or "").split())
    if len(query) < 2:
        return []
    data = _get(GEOCODE_URL, {"name": query, "count": count, "language": "en", "format": "json"})
    places = []
    for r in data.get("results") or []:
        parts = [r.get("name"), r.get("admin1"), r.get("country_code") or r.get("country")]
        label = ", ".join(p for p in parts if p)
        short = ", ".join(p for p in parts[:2] if p)
        places.append({"label": label, "name": short,
                       "latitude": round(float(r["latitude"]), 4),
                       "longitude": round(float(r["longitude"]), 4)})
    return places


# --- Stored values (settings table) -----------------------------------------------

def _read(conn, key):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row and row[0] else None


def _write(conn, key, value):
    with conn:
        if value is None:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))


def get_location(conn):
    return _read(conn, "weather_location")


def set_location(conn, name: str, latitude: float, longitude: float):
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Latitude must be -90 to 90 and longitude -180 to 180.")
    _write(conn, "weather_location", {"name": name, "latitude": latitude, "longitude": longitude})
    _write(conn, "weather_cache", None)   # old forecast belongs to the old place


def clear_location(conn):
    _write(conn, "weather_location", None)
    _write(conn, "weather_cache", None)


# --- Forecast ----------------------------------------------------------------------

def summarize(raw: dict) -> dict:
    """Pick out what the widget shows from an Open-Meteo forecast response."""
    try:
        current, daily = raw["current"], raw["daily"]
        code = int(current["weather_code"])
        label, icon = CONDITIONS.get(code, ("", "cloudy"))
        return {
            "temp": round(current["temperature_2m"]),
            "code": code,
            "label": label,
            "icon": icon,
            "is_day": bool(current.get("is_day", 1)),
            "high": round(daily["temperature_2m_max"][0]),
            "low": round(daily["temperature_2m_min"][0]),
            "precip": daily.get("precipitation_probability_max", [None])[0],
            "unit": "°F" if "F" in raw.get("current_units", {}).get("temperature_2m", "°F") else "°C",
        }
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise WeatherError(f"Unexpected weather data ({exc}).")


def fetch_forecast(latitude: float, longitude: float, units: str) -> dict:
    raw = _get(FORECAST_URL, {
        "latitude": latitude, "longitude": longitude,
        "current": "temperature_2m,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "temperature_unit": "celsius" if units == "celsius" else "fahrenheit",
        "timezone": "auto", "forecast_days": 1,
    })
    return summarize(raw)


def refresh(conn, units: str):
    """Fetch and cache the forecast. Returns an error message or None. Keeps old data on failure."""
    location = get_location(conn)
    if not location:
        return None
    cache = _read(conn, "weather_cache") or {}
    try:
        data = fetch_forecast(location["latitude"], location["longitude"], units)
    except WeatherError as exc:
        cache["error"] = str(exc)
        _write(conn, "weather_cache", cache)
        log.warning("Weather refresh failed: %s", exc)
        return str(exc)
    _write(conn, "weather_cache", {"data": data, "fetched_at": datetime.now().isoformat(timespec="seconds"),
                                   "error": None})
    return None


def status(conn) -> dict:
    """Location, cached data and last error, for the admin page."""
    return {"location": get_location(conn), **(_read(conn, "weather_cache") or {})}


def for_display(conn):
    """What /api/display sends: None (hide widget) or the data plus freshness info.

    Age is measured against the real clock (not the dev ?date= override)."""
    location = get_location(conn)
    cache = _read(conn, "weather_cache") or {}
    if not location or not cache.get("data"):
        return None
    fetched = datetime.fromisoformat(cache["fetched_at"])
    age = datetime.now() - fetched
    if age > TOO_OLD:
        return None
    return {**cache["data"], "place": location["name"],
            "stale": age > STALE_AFTER,
            "as_of": fetched.strftime("%-I:%M %p")}
