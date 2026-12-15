"""Running version and last auto-update, shown on the admin home page."""

import shutil
import subprocess
from datetime import datetime

import pytest

from app import version


@pytest.mark.skipif(not shutil.which("git"), reason="git not installed")
def test_current_reads_git(tmp_path):
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "Make the photos bigger"], check=True)
    v = version.current(tmp_path)
    assert len(v["commit"]) >= 7 and isinstance(v["date"], datetime)
    assert v["subject"] == "Make the photos bigger"


def test_current_outside_git(tmp_path):
    assert version.current(tmp_path / "nope") == {"commit": None, "date": None, "subject": None}


def test_last_update(tmp_path):
    assert version.last_update(tmp_path) is None
    (tmp_path / "update.log").write_text("2026-11-29 03:00 Up to date (abc1234).\n"
                                         "2026-11-30 03:00 Updated abc1234 -> def5678: Bigger photos\n\n")
    assert version.last_update(tmp_path) == "2026-11-30 03:00 Updated abc1234 -> def5678: Bigger photos"


def test_admin_home_shows_version(app, authed_client):
    app.config["VERSION"] = {"commit": "def5678", "date": datetime(2026, 11, 30, 14, 7),
                             "subject": "Bigger photos"}
    (app.config["DATA_DIR"] / "update.log").write_text("2026-11-30 03:00 Up to date (def5678).\n")
    page = authed_client.get("/admin/").data.decode()
    assert "Version def5678 · Nov 30, 2026 2:07 PM · Bigger photos" in page
    assert "Last update check: 2026-11-30 03:00 Up to date (def5678)." in page

    app.config["VERSION"] = {"commit": None, "date": None, "subject": None}
    assert "Version unknown" in authed_client.get("/admin/").data.decode()
