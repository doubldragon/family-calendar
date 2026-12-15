import pytest

from app import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("FAMCAL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("FAMCAL_DEV", raising=False)
    app = create_app({"TESTING": True})
    yield app


@pytest.fixture
def dev_app(tmp_path, monkeypatch):
    """App with FAMCAL_DEV options (?date=, ?time=) turned on."""
    monkeypatch.setenv("FAMCAL_DATA_DIR", str(tmp_path))
    return create_app({"TESTING": True, "DEV": True})


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def authed_client(client):
    """Client with a PIN already set and logged in."""
    client.post("/admin/setup", data={"pin": "1234", "confirm": "1234"})
    return client


@pytest.fixture(autouse=True)
def _reset_login_failures():
    from app import auth
    auth._failures.clear()
    yield
    auth._failures.clear()
