"""Seasonal and holiday color themes for the display.

A theme is three colors: a light background tint, an accent (today's highlight) and a
heading color. display.css mixes the other shades from these.

How a day's theme is chosen (mode "auto"):
  1. One-day holidays (New Year's Day, Valentine's, ...) use their own theme that day.
  2. Otherwise the month's theme: an override saved on the admin Theme page, or else
     the automatic one. The month of a major holiday (Halloween, Thanksgiving,
     Christmas, Easter) gets that holiday's theme; other months get their season.
Mode "off" uses the plain light theme every day. Holidays are US ones; seasons are
northern-hemisphere (meteorological: Dec-Feb winter, Mar-May spring, ...).
"""

import json
from datetime import date, timedelta

from .colors import normalize_hex

SETTINGS_KEY = "theme"
COLOR_FIELDS = ("bg", "accent", "secondary")

PRESETS = {
    # key:            label,              background, accent,    heading
    "plain":          ("Plain",            "#ffffff", "#2563eb", "#1f2329"),
    "winter":         ("Winter",           "#f3f7fb", "#2563eb", "#1e3a5f"),
    "spring":         ("Spring",           "#f4faf1", "#16a34a", "#9d174d"),
    "summer":         ("Summer",           "#fffaeb", "#d97706", "#0e7490"),
    "fall":           ("Fall",             "#fcf6ee", "#c2410c", "#78350f"),
    "halloween":      ("Halloween",        "#fdf4ea", "#ea580c", "#4c1d95"),
    "thanksgiving":   ("Thanksgiving",     "#fbf4e9", "#b45309", "#7c2d12"),
    "christmas":      ("Christmas",        "#fbf7f1", "#c0392b", "#166534"),
    "easter":         ("Easter",           "#faf7ff", "#8b5cf6", "#be185d"),
    "new_year":       ("New Year",         "#f8f7f2", "#b8860b", "#111827"),
    "valentines":     ("Valentine's Day",  "#fff4f6", "#e11d48", "#9f1239"),
    "st_patricks":    ("St. Patrick's Day", "#f1f9f2", "#15803d", "#14532d"),
    "mothers_day":    ("Mother's Day",     "#fdf3f9", "#db2777", "#831843"),
    "fathers_day":    ("Father's Day",     "#f2f6fb", "#1d4ed8", "#1e3a8a"),
    "independence":   ("4th of July",      "#f5f7fc", "#b91c1c", "#1e3a8a"),
}

SEASON_BY_MONTH = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
                   6: "summer", 7: "summer", 8: "summer", 9: "fall", 10: "fall", 11: "fall"}


def preset(key: str) -> dict:
    label, bg, accent, secondary = PRESETS[key]
    return {"key": key, "label": label, "bg": bg, "accent": accent, "secondary": secondary}


# --- Holidays --------------------------------------------------------------------------

def easter(year: int) -> date:
    """Western (Gregorian) Easter Sunday: the anonymous Gregorian algorithm."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th weekday (Monday = 0) of a month, e.g. the 4th Thursday of November."""
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def major_holidays(year: int) -> dict:
    """Holidays whose whole month takes their theme: {month: (preset key, date)}."""
    e = easter(year)
    return {
        e.month: ("easter", e),
        10: ("halloween", date(year, 10, 31)),
        11: ("thanksgiving", nth_weekday(year, 11, 3, 4)),
        12: ("christmas", date(year, 12, 25)),
    }


def holiday_days(year: int) -> dict:
    """One-day holidays: {date: (name, preset key)}."""
    return {
        date(year, 1, 1): ("New Year's Day", "new_year"),
        date(year, 2, 14): ("Valentine's Day", "valentines"),
        date(year, 3, 17): ("St. Patrick's Day", "st_patricks"),
        nth_weekday(year, 5, 6, 2): ("Mother's Day", "mothers_day"),
        nth_weekday(year, 6, 6, 3): ("Father's Day", "fathers_day"),
        date(year, 7, 4): ("4th of July", "independence"),
        date(year, 12, 31): ("New Year's Eve", "new_year"),
    }


# --- Settings ----------------------------------------------------------------------------

def default_settings() -> dict:
    return {"mode": "auto", "holiday_days": True, "months": {}}


def load(conn) -> dict:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)).fetchone()
    settings = default_settings()
    if row and row[0]:
        try:
            settings.update(json.loads(row[0]))
        except ValueError:
            pass
    return settings


def save(conn, settings: dict):
    with conn:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (SETTINGS_KEY, json.dumps(settings)))


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def set_month(conn, year: int, month: int, preset_key: str, colors: dict):
    """Save a month override. colors: {bg, accent, secondary} as hex."""
    if preset_key not in PRESETS:
        raise ValueError("Unknown theme.")
    clean = {}
    for field in COLOR_FIELDS:
        value = normalize_hex(colors.get(field))
        if value is None:
            raise ValueError("Pick all three colors.")
        clean[field] = value
    settings = load(conn)
    settings["months"][month_key(year, month)] = {"preset": preset_key, **clean}
    save(conn, settings)


def reset_month(conn, year: int, month: int):
    settings = load(conn)
    settings["months"].pop(month_key(year, month), None)
    save(conn, settings)


def set_options(conn, mode: str, holiday_days_on: bool):
    if mode not in ("auto", "off"):
        raise ValueError("Unknown mode.")
    settings = load(conn)
    settings.update(mode=mode, holiday_days=bool(holiday_days_on))
    save(conn, settings)


# --- Choosing --------------------------------------------------------------------------------

def auto_month_preset(year: int, month: int) -> str:
    major = major_holidays(year).get(month)
    return major[0] if major else SEASON_BY_MONTH[month]


def month_theme(year: int, month: int, settings: dict) -> dict:
    """The month's theme (ignoring one-day holidays), with how it was chosen."""
    auto_key = auto_month_preset(year, month)
    override = settings["months"].get(month_key(year, month))
    if override and override.get("preset") in PRESETS:
        theme = {**preset(override["preset"]), **{f: override[f] for f in COLOR_FIELDS if override.get(f)}}
        theme["changed"] = True
    else:
        theme = {**preset(auto_key), "changed": False}
    theme["auto_key"] = auto_key
    return theme


def theme_for_day(day: date, settings: dict) -> dict:
    """{key, label, bg, accent, secondary, reason} for the display."""
    if settings.get("mode") == "off":
        return {**preset("plain"), "reason": "Themes off"}
    if settings.get("holiday_days", True):
        holiday = holiday_days(day.year).get(day)
        if holiday:
            return {**preset(holiday[1]), "label": holiday[0], "reason": "holiday"}
    theme = month_theme(day.year, day.month, settings)
    return {k: theme[k] for k in ("key", "label", *COLOR_FIELDS)} | {"reason": "month"}


def month_plan(start: date, count: int, settings: dict) -> list:
    """The next `count` months from `start`'s month, for the admin overview."""
    plan, year, month = [], start.year, start.month
    for _ in range(count):
        theme = month_theme(year, month, settings)
        days = sorted((d, name, key) for d, (name, key) in holiday_days(year).items() if d.month == month)
        major = major_holidays(year).get(month)
        plan.append({
            "year": year, "month": month, "key": month_key(year, month),
            "name": date(year, month, 1).strftime("%B %Y"),
            "theme": theme,
            "auto_label": PRESETS[theme["auto_key"]][0],
            "major": {"label": PRESETS[major[0]][0], "date": major[1]} if major else None,
            "days": [{"date": d, "name": name, **preset(key)} for d, name, key in days],
        })
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return plan
