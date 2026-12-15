"""Settings: built-in defaults, overridden by <data dir>/settings.toml."""

import os
import secrets
import shutil
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_SETTINGS = PROJECT_ROOT / "deploy" / "settings.example.toml"

DEFAULTS = {
    "calendar_width_pct": 80, 
    "calendar_weeks": 5,                 # rows shown; the top row is always the current week
    "screen_off": "23:00",
    "screen_on": "06:30",
    "weather_units": "fahrenheit",       # location is set on the admin Weather page
    "color_min_distance": 20,
    "calendar_refresh_minutes": 15,
}


def data_dir() -> Path:
    """Folder holding the DB, settings.toml, backups and logs (outside the repo)."""
    path = Path(os.environ.get("FAMCAL_DATA_DIR", "~/family-calendar-data")).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_settings(directory: Path) -> dict:
    """Return DEFAULTS merged with settings.toml, creating the file from the example if missing."""
    settings_file = directory / "settings.toml"
    if not settings_file.exists() and EXAMPLE_SETTINGS.exists():
        shutil.copy(EXAMPLE_SETTINGS, settings_file)

    settings = dict(DEFAULTS)
    if settings_file.exists():
        with settings_file.open("rb") as f:
            user = tomllib.load(f)
        unknown = set(user) - set(DEFAULTS)
        if unknown:
            print(f"settings.toml: ignoring unknown keys {sorted(unknown)}")
        settings.update({k: v for k, v in user.items() if k in DEFAULTS})
    return settings


def secret_key(directory: Path) -> str:
    """Persistent session-signing key, so admin logins survive restarts."""
    key_file = directory / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
        key_file.chmod(0o600)
    return key_file.read_text().strip()
