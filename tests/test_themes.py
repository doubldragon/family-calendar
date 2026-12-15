"""Seasonal / holiday themes: holiday dates, month rules, overrides, admin page, display API."""

from datetime import date

import pytest

from app import themes
from app.db import connect, migrate


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    migrate(c)
    return c


@pytest.mark.parametrize("year, expected", [
    (2024, date(2024, 3, 31)), (2025, date(2025, 4, 20)), (2026, date(2026, 4, 5)),
    (2027, date(2027, 3, 28)), (2028, date(2028, 4, 16)), (2038, date(2038, 4, 25)),
])
def test_easter(year, expected):
    assert themes.easter(year) == expected


def test_floating_holidays():
    assert themes.nth_weekday(2026, 11, 3, 4) == date(2026, 11, 26)     # Thanksgiving
    days = themes.holiday_days(2027)
    assert days[date(2027, 5, 9)][0] == "Mother's Day"
    assert days[date(2027, 6, 20)][0] == "Father's Day"


def test_every_month_has_a_preset():
    for year in (2026, 2027):
        for month in range(1, 13):
            assert themes.auto_month_preset(year, month) in themes.PRESETS


def test_month_rules_follow_easter():
    assert [themes.auto_month_preset(2027, m) for m in range(1, 13)] == [
        "winter", "winter", "easter", "spring", "spring", "summer",
        "summer", "summer", "fall", "halloween", "thanksgiving", "christmas"]
    assert themes.auto_month_preset(2026, 3) == "spring"
    assert themes.auto_month_preset(2026, 4) == "easter"


def test_day_theme_holidays_override_month():
    s = themes.default_settings()
    assert themes.theme_for_day(date(2026, 12, 10), s)["key"] == "christmas"
    nye = themes.theme_for_day(date(2026, 12, 31), s)
    assert (nye["key"], nye["label"], nye["reason"]) == ("new_year", "New Year's Eve", "holiday")
    s["holiday_days"] = False
    assert themes.theme_for_day(date(2026, 12, 31), s)["key"] == "christmas"
    s["mode"] = "off"
    assert themes.theme_for_day(date(2026, 12, 10), s)["key"] == "plain"


def test_month_override_and_reset(conn):
    themes.set_month(conn, 2027, 1, "fall", {"bg": "#FFFFFF", "accent": "#123456", "secondary": "#000000"})
    s = themes.load(conn)
    t = themes.theme_for_day(date(2027, 1, 15), s)
    assert (t["key"], t["accent"], t["bg"]) == ("fall", "#123456", "#ffffff")
    assert themes.theme_for_day(date(2027, 1, 1), s)["key"] == "new_year"     # holiday day still wins
    plan = themes.month_plan(date(2027, 1, 5), 2, s)
    assert plan[0]["theme"]["changed"] and plan[0]["auto_label"] == "Winter"
    assert not plan[1]["theme"]["changed"]
    themes.reset_month(conn, 2027, 1)
    assert themes.theme_for_day(date(2027, 1, 15), themes.load(conn))["key"] == "winter"

    with pytest.raises(ValueError):
        themes.set_month(conn, 2027, 1, "nope", {})
    with pytest.raises(ValueError):
        themes.set_month(conn, 2027, 1, "fall", {"bg": "red", "accent": "#123456", "secondary": "#000000"})


def test_month_plan_wraps_year():
    plan = themes.month_plan(date(2026, 11, 30), 12, themes.default_settings())
    assert [p["key"] for p in plan][:3] == ["2026-11", "2026-12", "2027-01"]
    assert plan[1]["major"]["label"] == "Christmas"
    assert [d["name"] for d in plan[1]["days"]] == ["New Year's Eve"]


# --- Admin page and display ---------------------------------------------------------

def test_theme_page_requires_pin(client):
    assert client.get("/admin/theme").status_code == 302


def test_theme_page_and_edits(authed_client):
    page = authed_client.get("/admin/theme").data
    assert b"Thanksgiving" in page and b"Christmas" in page and b"Preview" in page

    resp = authed_client.post("/admin/theme/month/2027-02", data={
        "preset": "valentines", "bg": "#fff4f6", "accent": "#e11d48", "secondary": "#9f1239"},
        follow_redirects=True)
    assert b"Saved the theme for February 2027" in resp.data
    assert authed_client.get("/api/display?theme_preview=2027-02").json["theme"]["key"] == "valentines"

    resp = authed_client.post("/admin/theme/month/2027-02", data={"preset": "valentines", "bg": "x"},
                              follow_redirects=True)
    assert b"Pick all three colors" in resp.data
    resp = authed_client.post("/admin/theme/month/2027-02/reset", follow_redirects=True)
    assert b"back to its automatic theme" in resp.data
    assert authed_client.get("/api/display?theme_preview=2027-02").json["theme"]["key"] == "winter"
    assert authed_client.post("/admin/theme/month/2027-13").status_code == 404


def test_theme_off_and_holiday_toggle(authed_client):
    authed_client.post("/admin/theme/options", data={"mode": "off", "holiday_days": ["0"]})
    assert authed_client.get("/api/display").json["theme"]["key"] == "plain"
    authed_client.post("/admin/theme/options", data={"mode": "auto", "holiday_days": ["0", "1"]})
    assert authed_client.get("/api/display").json["theme"]["key"] != "plain"


def test_display_uses_todays_theme(dev_app):
    d = dev_app.test_client().get("/api/display?date=2026-10-15").json
    assert d["theme"]["key"] == "halloween" and set(d["theme"]) >= {"bg", "accent", "secondary", "label"}
    assert dev_app.test_client().get("/api/display?date=2026-07-04").json["theme"]["label"] == "4th of July"
