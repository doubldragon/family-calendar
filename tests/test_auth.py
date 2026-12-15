from app import auth


def test_admin_redirects_to_setup_when_no_pin(client):
    resp = client.get("/admin/")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/admin/setup")


def test_setup_rejects_bad_pins(client):
    resp = client.post("/admin/setup", data={"pin": "12", "confirm": "12"}, follow_redirects=True)
    assert b"4 to 8 digits" in resp.data
    resp = client.post("/admin/setup", data={"pin": "1234", "confirm": "9999"}, follow_redirects=True)
    assert b"match" in resp.data
    assert client.get("/admin/").headers["Location"].endswith("/admin/setup")


def test_setup_logs_in_and_cannot_rerun(authed_client):
    assert authed_client.get("/admin/").status_code == 200
    # Setup page is closed once a PIN exists
    assert authed_client.get("/admin/setup").status_code == 302


def test_login_flow(authed_client):
    authed_client.post("/admin/logout")
    resp = authed_client.get("/admin/")
    assert "/admin/login" in resp.headers["Location"]

    resp = authed_client.post("/admin/login", data={"pin": "0000"}, follow_redirects=True)
    assert b"Wrong PIN" in resp.data

    resp = authed_client.post("/admin/login?next=/admin/", data={"pin": "1234"})
    assert resp.status_code == 302
    assert authed_client.get("/admin/").status_code == 200


def test_login_ignores_offsite_next(authed_client):
    authed_client.post("/admin/logout")
    resp = authed_client.post("/admin/login?next=//evil.example/", data={"pin": "1234"})
    assert resp.headers["Location"].endswith("/admin/")


def test_lockout_after_repeated_failures(authed_client):
    auth._failures.clear()
    authed_client.post("/admin/logout")
    for _ in range(auth.MAX_FAILURES):
        authed_client.post("/admin/login", data={"pin": "0000"})
    resp = authed_client.post("/admin/login", data={"pin": "1234"}, follow_redirects=True)
    assert b"Too many wrong PINs" in resp.data
    auth._failures.clear()


def test_display_is_public(client):
    assert client.get("/display").status_code == 200
