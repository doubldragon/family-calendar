from app import config


def test_defaults_when_example_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "EXAMPLE_SETTINGS", tmp_path / "nope.toml")
    assert config.load_settings(tmp_path) == config.DEFAULTS


def test_example_copied_on_first_run(tmp_path):
    settings = config.load_settings(tmp_path)
    assert (tmp_path / "settings.toml").exists()
    assert settings["calendar_width_pct"] == 75


def test_user_values_override_defaults(tmp_path):
    (tmp_path / "settings.toml").write_text(
        'calendar_width_pct = 70\nscreen_off = "22:30"\nbogus = 1\n'
    )
    settings = config.load_settings(tmp_path)
    assert settings["calendar_width_pct"] == 70
    assert settings["screen_off"] == "22:30"
    assert settings["screen_on"] == "06:30"  # default kept
    assert "bogus" not in settings


def test_secret_key_is_stable(tmp_path):
    assert config.secret_key(tmp_path) == config.secret_key(tmp_path)


def test_data_dir_from_env(tmp_path, monkeypatch):
    target = tmp_path / "custom"
    monkeypatch.setenv("FAMCAL_DATA_DIR", str(target))
    assert config.data_dir() == target
    assert target.is_dir()
