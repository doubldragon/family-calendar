"""Which code is running (git commit and date) and how the last auto-update went."""

import subprocess
from datetime import datetime
from pathlib import Path

from .config import PROJECT_ROOT

UPDATE_LOG = "update.log"


def current(root: Path = PROJECT_ROOT) -> dict:
    """{commit, date, subject} of the checked-out commit; commit is None outside a git checkout."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%h%x00%cI%x00%s"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
        commit, stamp, subject = out.split("\0", 2)
        return {"commit": commit, "date": datetime.fromisoformat(stamp), "subject": subject}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"commit": None, "date": None, "subject": None}


def last_update(data_dir: Path) -> str | None:
    """Last line of update.log (written by deploy/update.sh), if any."""
    try:
        lines = (data_dir / UPDATE_LOG).read_text(errors="replace").splitlines()
    except OSError:
        return None
    lines = [line for line in lines if line.strip()]
    return lines[-1] if lines else None
