"""Weather: Open-Meteo parsing, caching/staleness, admin Weather page, display API."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import weather
from app.db import connect, migrate

FIXTURES = Path(__file__).parent / "fixtures"
FORECAST = json.loads((FIXTURES / "open-meteo.json").read_text())
GEOCODE = json.loads((FIXTURES / "open-meteo-geocode.json").read_text())


class FakeResponse:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


@pytest.fixture
def fake_get(monkeypatch):
    calls = []

    def install(response):
        def get(url, params=None, **kwargs):
            calls.append((url, params))
            if isinstance(response, Exception):
                raise response
            return response
        monkeypatch.setattr(weather.requests, "get", get)
    install.calls = calls
    return install


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    migrate(c)
    return c


# --- Parsing ---

def test_summarize_fixture():
    s = weather.summarize(FORECAST)
    assert set(s) == {"temp", "code", "label", "icon", "is_day", "high", "low", "precip", "unit"}
    assert s["unit"] == "°F"
    assert isinstance(s["temp"], int) and s["low"] <= s["high"]
    assert s["label"] and s["icon"] in {"clear", "partly", "cloudy", "fog", "rain", "snow", "thunder"}


def test_summarize_rejects_bad_data():
    with pytest.raises(weather.WeatherError):
        weather.summarize({"current": {}})


def test_every_wmo_code_has_a_known_icon():
    for code, (label, icon) in weather.CONDITIONS.items():
        assert label and icon in {"clear", "partly", "cloudy", "fog", "rain", "snow", "thunder"}, code


def test_search_places(fake_get):
    fake_get(FakeResponse(200, GEOCODE))
    places = weather.search_places("  Springfield ")
    assert places[0]["label"] == "Springfield, Missouri, US"
    assert places[0]["name"] == "Springfield, Missouri"
    assert isinstance(places[0]["latitude"], float)
    assert fake_get.calls[0][1]["name"] == "Springfield"
    assert weather.search_places("x") == []                 # too short: no request


def test_search_places_no_results_and_errors(fake_get):
    fake_get(FakeResponse(200, {"generationtime_ms": 0.1}))
    assert weather.search_places("Nowhereville") == []
    fake_get(FakeResponse(500, {}))
    with pytest.raises(weather.WeatherError, match="500"):
        weather.search_places("Chicago")


def test_forecast_request_uses_units(fake_get):
    fake_get(FakeResponse(200, FORECAST))
    weather.fetch_forecast(41.88, -87.63, "celsius")
    assert fake_get.calls[-1][1]["temperature_unit"] == "celsius"
    weather.fetch_forecast(41.88, -87.63, "fahrenheit")
    assert fake_get.calls[-1][1]["temperature_unit"] == "fahrenheit"


# --- Storage, caching, staleness ---

def test_no_location_means_hidden(conn, fake_get):
    fake_get(AssertionError("should not be called"))
    assert weather.refresh(conn, "fahrenheit") is None
    assert weather.for_display(conn) is None


def test_refresh_caches_and_keeps_old_data_on_failure(conn, fake_get):
    weather.set_location(conn, "Chicago, Illinois", 41.88, -87.63)
    fake_get(FakeResponse(200, FORECAST))
    assert weather.refresh(conn, "fahrenheit") is None
    shown = weather.for_display(conn)
    assert shown["place"] == "Chicago, Illinois" and shown["stale"] is False
    assert shown["temp"] == weather.summarize(FORECAST)["temp"]

    import requests
    fake_get(requests.ConnectionError())
    assert "Couldn't reach" in weather.refresh(conn, "fahrenheit")
    assert weather.for_display(conn)["temp"] == shown["temp"]      # last good data still shown
    assert "Couldn't reach" in weather.status(conn)["error"]


def _age_cache(conn, delta):
    row = conn.execute("SELECT value FROM settings WHERE key='weather_cache'").fetchone()
    cache = json.loads(row[0])
    cache["fetched_at"] = (datetime.now() - delta).isoformat(timespec="seconds")
    conn.execute("UPDATE settings SET value=? WHERE key='weather_cache'", (json.dumps(cache),))
    conn.commit()


def test_staleness(conn, fake_get):
    weather.set_location(conn, "Chicago", 41.88, -87.63)
    fake_get(FakeResponse(200, FORECAST))
    weather.refresh(conn, "fahrenheit")
    _age_cache(conn, timedelta(hours=2))
    shown = weather.for_display(conn)
    assert shown["stale"] is True and shown["as_of"]
    _age_cache(conn, timedelta(hours=13))
    assert weather.for_display(conn) is None                         # too old: hide


def test_changing_location_drops_old_forecast(conn, fake_get):
    weather.set_location(conn, "Chicago", 41.88, -87.63)
    fake_get(FakeResponse(200, FORECAST))
    weather.refresh(conn, "fahrenheit")
    weather.set_location(conn, "Denver", 39.74, -104.99)
    assert weather.for_display(conn) is None
    with pytest.raises(ValueError):
        weather.set_location(conn, "Nowhere", 95, 0)
    weather.clear_location(conn)
    assert weather.status(conn) == {"location": None}


# --- Admin page and display API ---

@pytest.fixture
def forecast_ok(monkeypatch):
    monkeypatch.setattr(weather, "fetch_forecast", lambda lat, lon, units: weather.summarize(FORECAST))


def test_weather_page_requires_pin(client):
    assert client.get("/admin/weather").status_code == 302


def test_search_and_pick_location(authed_client, monkeypatch, forecast_ok):
    monkeypatch.setattr(weather, "search_places", lambda q: [
        {"label": "Springfield, Illinois, US", "name": "Springfield, Illinois", "latitude": 39.8017, "longitude": -89.6437}])
    page = authed_client.get("/admin/weather?q=Springfield").data
    assert b"Springfield, Illinois, US" in page and b"Use this" in page

    resp = authed_client.post("/admin/weather", data={"name": "Springfield, Illinois",
                              "latitude": "39.8017", "longitude": "-89.6437"}, follow_redirects=True)
    assert b"Weather location set to Springfield, Illinois" in resp.data
    assert b"H " in resp.data                                  # preview shows the forecast
    home = authed_client.get("/admin/").data
    assert b"Springfield, Illinois" in home

    d = authed_client.get("/api/display").json
    assert d["weather"]["place"] == "Springfield, Illinois"
    assert d["weather"]["temp"] == weather.summarize(FORECAST)["temp"]


def test_search_errors_shown(authed_client, monkeypatch):
    def boom(q):
        raise weather.WeatherError("Couldn't reach the weather service (ConnectionError).")
    monkeypatch.setattr(weather, "search_places", boom)
    assert b"Couldn&#39;t reach the weather service" in authed_client.get("/admin/weather?q=Chicago").data
    monkeypatch.setattr(weather, "search_places", lambda q: [])
    assert b"No places found" in authed_client.get("/admin/weather?q=Zzzz").data


def test_manual_coordinates_and_validation(authed_client, forecast_ok):
    bad = authed_client.post("/admin/weather", data={"name": "X", "latitude": "abc", "longitude": "1"},
                             follow_redirects=True)
    assert b"valid latitude" in bad.data
    out = authed_client.post("/admin/weather", data={"name": "", "latitude": "100", "longitude": "1"},
                             follow_redirects=True)
    assert b"Latitude must be" in out.data
    ok = authed_client.post("/admin/weather", data={"name": "", "latitude": "41.8781", "longitude": "-87.6298"},
                            follow_redirects=True)
    assert b"Custom location" in ok.data


def test_remove_location_hides_widget(authed_client, forecast_ok):
    authed_client.post("/admin/weather", data={"name": "Home", "latitude": "41.88", "longitude": "-87.63"})
    assert authed_client.get("/api/display").json["weather"] is not None
    authed_client.post("/admin/weather/clear")
    assert authed_client.get("/api/display").json["weather"] is None


def test_failed_first_fetch_still_saves_location(authed_client, monkeypatch):
    def boom(lat, lon, units):
        raise weather.WeatherError("The weather service returned an error (503).")
    monkeypatch.setattr(weather, "fetch_forecast", boom)
    resp = authed_client.post("/admin/weather", data={"name": "Home", "latitude": "41.88", "longitude": "-87.63"},
                              follow_redirects=True)
    assert b"couldn&#39;t be loaded yet" in resp.data and b"503" in resp.data
    assert authed_client.get("/api/display").json["weather"] is None   # nothing to show yet
