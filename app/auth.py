"""PINs: the shared one for the admin pages, and each member's own, for the pages members use."""

import hashlib
import re
import time
from functools import wraps
from urllib.parse import urlparse

from flask import (Blueprint, current_app, flash, redirect, render_template, request, session,
                   url_for)
from itsdangerous import BadData, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from .models import get_member, get_setting, set_setting

bp = Blueprint("auth", __name__, url_prefix="/admin")

PIN_RE = re.compile(r"^\d{4,8}$")
PIN_RULE = "PIN must be 4 to 8 digits."
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60
LOCKED_OUT = f"Too many wrong PINs. Try again in {LOCKOUT_SECONDS} seconds."
_failures: dict[str, list[float]] = {}  # client IP (and member) -> recent failure timestamps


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


def _locked_out(key) -> bool:
    now = time.monotonic()
    recent = [t for t in _failures.get(key, []) if now - t < LOCKOUT_SECONDS]
    _failures[key] = recent
    return len(recent) >= MAX_FAILURES


def pin_error(pin: str, member=None) -> str | None:
    """Check a PIN: the member's, or the admin PIN. None if it's right, else a message."""
    key = request.remote_addr or "?"
    if member:
        key += f"/member {member['id']}"
    if _locked_out(key):
        return LOCKED_OUT
    if check_password_hash(member["pin_hash"] if member else get_setting("admin_pin_hash"), pin):
        _failures.pop(key, None)
        return None
    _failures.setdefault(key, []).append(time.monotonic())
    return "Wrong PIN."


# --- Members' pages: remembering a phone --------------------------------------------
# Used by the chores page; other pages for members can use signed_in_user() and is_admin() too.
# The phone keeps a signed token in local storage, never the PIN. The token includes a
# fingerprint of the PIN's hash, so changing or removing a PIN signs that person's phones out.

ADMIN_TOKEN_SECONDS = 30 * 86400   # like the admin pages; members stay signed in


def _tokens():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="member-device")


def _fingerprint(pin_hash: str) -> str:
    return hashlib.sha256(pin_hash.encode()).hexdigest()[:16]


def device_token(member=None) -> str:
    """A token for this member, or for the admin."""
    pin_hash = member["pin_hash"] if member else get_setting("admin_pin_hash")
    return _tokens().dumps([member["id"] if member else "admin", _fingerprint(pin_hash)])


def is_admin(user) -> bool:
    """Whether a signed_in_user() is an admin: the admin PIN, or a member set as one."""
    return user == "admin" or bool(user["is_admin"])


def signed_in_user():
    """Who the request's token belongs to: a member row, "admin", or None."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme != "Bearer":
        return None
    try:
        who, fingerprint = _tokens().loads(token)
        if who == "admin":
            _tokens().loads(token, max_age=ADMIN_TOKEN_SECONDS)
    except BadData:
        return None
    user = who if who == "admin" else get_member(who)
    if user is None:
        return None
    pin_hash = get_setting("admin_pin_hash") if who == "admin" else user["pin_hash"]
    return user if pin_hash and _fingerprint(pin_hash) == fingerprint else None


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
            flash(PIN_RULE, "error")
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
        error = pin_error(request.form.get("pin", ""))
        if error is None:
            _log_in()
            return redirect(_safe_next(request.args.get("next")))
        flash(error, "error")
    return render_template("admin/login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
