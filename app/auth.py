"""Shared-PIN protection for the admin pages."""

import re
import time
from functools import wraps
from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .models import get_setting, set_setting

bp = Blueprint("auth", __name__, url_prefix="/admin")

PIN_RE = re.compile(r"^\d{4,8}$")
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60
_failures: dict[str, list[float]] = {}  # client IP -> recent failure timestamps


def pin_is_set() -> bool:
    return get_setting("admin_pin_hash") is not None


def require_pin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not pin_is_set():
            return redirect(url_for("auth.setup"))
        if not session.get("authed"):
            return redirect(url_for("auth.login", next=request.full_path))
        return view(*args, **kwargs)

    return wrapped


def _safe_next(target):
    """Only allow redirects back to this site."""
    if target and urlparse(target).netloc == "" and target.startswith("/"):
        return target
    return url_for("admin.index")


def _locked_out(ip) -> bool:
    now = time.monotonic()
    recent = [t for t in _failures.get(ip, []) if now - t < LOCKOUT_SECONDS]
    _failures[ip] = recent
    return len(recent) >= MAX_FAILURES


def _log_in():
    session.clear()
    session.permanent = True  # stays logged in for PERMANENT_SESSION_LIFETIME
    session["authed"] = True


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    if pin_is_set():
        return redirect(url_for("admin.index"))
    if request.method == "POST":
        pin = request.form.get("pin", "")
        if not PIN_RE.match(pin):
            flash("PIN must be 4 to 8 digits.", "error")
        elif pin != request.form.get("confirm", ""):
            flash("PINs don't match.", "error")
        else:
            set_setting("admin_pin_hash", generate_password_hash(pin))
            _log_in()
            flash("PIN set.", "ok")
            return redirect(url_for("admin.index"))
    return render_template("admin/setup.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if not pin_is_set():
        return redirect(url_for("auth.setup"))
    if request.method == "POST":
        ip = request.remote_addr or "?"
        if _locked_out(ip):
            flash(f"Too many wrong PINs. Try again in {LOCKOUT_SECONDS} seconds.", "error")
        elif check_password_hash(get_setting("admin_pin_hash"), request.form.get("pin", "")):
            _failures.pop(ip, None)
            _log_in()
            return redirect(_safe_next(request.args.get("next")))
        else:
            _failures.setdefault(ip, []).append(time.monotonic())
            flash("Wrong PIN.", "error")
    return render_template("admin/login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
