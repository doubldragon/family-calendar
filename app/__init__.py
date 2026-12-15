"""Family Calendar & Chore Board."""

import logging
import os
import uuid
from datetime import timedelta

from flask import Flask

from . import config, db, version


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    directory = config.data_dir()
    app.config.update(
        DATA_DIR=directory,
        DATABASE=directory / "app.db",
        SETTINGS=config.load_settings(directory),
        SECRET_KEY=config.secret_key(directory),
        DEV=os.environ.get("FAMCAL_DEV") == "1",
        # Changes on every restart; the kiosk reloads itself when it sees a new value.
        BOOT_ID=uuid.uuid4().hex[:12],
        VERSION=version.current(),        # git commit + date, shown on the admin home page
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)

    from . import auth
    from .routes import admin, display

    app.register_blueprint(auth.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(display.bp)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from . import scheduler
    scheduler.start(app)

    return app
