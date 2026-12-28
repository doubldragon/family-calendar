"""Members' own PINs on the chores page: signing in, what each person sees, and the admin's controls."""

from datetime import date

import pytest

from app import auth, models

D = date(2026, 12, 9)
Q = f"?date={D}"


@pytest.fixture
def ids(dev_app):
    """Alex has Dishes today, both have Rake; Blair has Dishes tomorrow."""
    with dev_app.test_request_context():
        a = models.create_member("Alex", "#e6194b")
        b = models.create_member("Blair", "#000075")
        dishes = models.create_rotating_chore("Dishes", [a, b], list(range(7)), a, D)
        rake = models.create_dated_chores("Rake", [a, b], [D])[0]
    return {"alex": a, "blair": b, "dishes": dishes, "rake": rake}


@pytest.fixture
def web(dev_app):
    client = dev_app.test_client()
    client.post("/admin/setup", data={"pin": "9999", "confirm": "9999"})
    return client


def sign_in(web, who, pin, create=False):
    return web.post("/chores/sign-in", json={"who": who, "pin": pin, "create": create})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def view(web, token):
    return web.get("/chores/view" + Q, headers=bearer(token))


def mark(web, token, chore, member):
    return web.put(f"/api/chores/{chore}/done{Q}", headers=bearer(token),
                   json={"member_id": member, "date": D.isoformat(), "done": True}).status_code


def test_create_a_pin_then_use_it(web, ids):
    assert 'data-has-pin="true"' not in web.get("/chores").text.split('data-who="admin"')[0]
    resp = sign_in(web, ids["alex"], "12", create=True)
    assert resp.status_code == 400 and "4 to 8 digits" in resp.json["error"]
    token = sign_in(web, ids["alex"], "1234", create=True).json["token"]
    assert view(web, token).status_code == 200
    assert web.get("/chores").text.count('data-has-pin="true"') == 2           # Alex and Admin
    assert sign_in(web, ids["alex"], "4321").status_code == 403
    assert view(web, sign_in(web, ids["alex"], "1234").json["token"]).status_code == 200


def test_an_existing_pin_cant_be_replaced_by_creating_one(web, ids):
    assert sign_in(web, ids["alex"], "1234").json["has_pin"] is False          # none yet: 409, not an error
    sign_in(web, ids["alex"], "1234", create=True)
    resp = sign_in(web, ids["alex"], "5555", create=True)
    assert resp.status_code == 409 and resp.json["has_pin"] is True and "token" not in resp.json
    assert sign_in(web, ids["alex"], "1234").status_code == 200


def test_members_see_only_their_own(web, ids):
    html = view(web, sign_in(web, ids["blair"], "1234", create=True).json["token"]).text
    today, rest = html.split("Tomorrow's Chores")
    assert 'who-name">Blair' in today and "Rake" in today and "Dishes" not in today
    assert today.count("checkbox") == 1 and "Dishes" in rest
    assert "Your Stats" in rest and rest.count("<dl") == 1 and "Alex" not in html


def test_admin_sees_everyone(web, ids):
    html = view(web, sign_in(web, "admin", "9999").json["token"]).text
    assert 'who-name">Admin' in html and html.count("checkbox") == 3 and html.count("<dl") == 2


def test_who_can_check_off_what(web, ids):
    blair = sign_in(web, ids["blair"], "1234", create=True).json["token"]
    admin = sign_in(web, "admin", "9999").json["token"]
    assert mark(web, blair, ids["rake"], ids["blair"]) == 200
    assert mark(web, blair, ids["dishes"], ids["alex"]) == 403
    assert mark(web, admin, ids["dishes"], ids["alex"]) == 200
    assert mark(web, "nonsense", ids["rake"], ids["blair"]) == 401
    assert web.put(f"/api/chores/{ids['rake']}/done", json={}).status_code == 401
    assert web.get("/chores/view").status_code == 401                          # an admin cookie isn't enough


def test_admin_member(web, ids):
    page = f"/admin/members/{ids['blair']}"

    def switch(**form):
        return web.post(page + "/admin", data=form, follow_redirects=True).text

    assert "Set a PIN for Blair first" in switch(on="on")                      # or anyone could claim it
    token = sign_in(web, ids["blair"], "1234", create=True).json["token"]
    assert mark(web, token, ids["dishes"], ids["alex"]) == 403
    assert "Blair is now an admin" in switch(on="on")
    html = view(web, token).text                                               # no new sign-in needed
    assert 'who-name">Blair <small>Admin</small>' in html
    assert html.count("checkbox") == 3 and html.count("<dl") == 2
    assert html.index(f'data-member="{ids["blair"]}"') < html.index(f'data-member="{ids["alex"]}"')
    assert mark(web, token, ids["dishes"], ids["alex"]) == 200
    assert "· admin" in web.get("/admin/members").text

    assert "no longer an admin" in switch()
    assert mark(web, token, ids["dishes"], ids["alex"]) == 403


def test_admin_member_and_pin_changes(web, ids, dev_app):
    pin = f"/admin/members/{ids['blair']}/pin"

    def is_admin():
        with dev_app.test_request_context():
            return bool(models.get_member(ids["blair"])["is_admin"])

    web.post(pin, data={"pin": "1234"})
    web.post(f"/admin/members/{ids['blair']}/admin", data={"on": "on"})
    web.post(pin, data={"pin": "5678"})
    assert is_admin()                                                          # a new PIN keeps it
    web.post(pin, data={"pin": "", "remove": "1"})
    assert not is_admin()
    token = sign_in(web, ids["blair"], "1111", create=True).json["token"]
    assert mark(web, token, ids["dishes"], ids["alex"]) == 403


def test_changing_or_removing_a_pin_signs_phones_out(web, ids):
    page = f"/admin/members/{ids['alex']}"
    first = sign_in(web, ids["alex"], "1234", create=True).json["token"]
    web.post(page + "/pin", data={"pin": "abcd"})
    assert view(web, first).status_code == 200                                 # invalid: nothing changed
    web.post(page + "/pin", data={"pin": "5678"})
    assert view(web, first).status_code == 401
    second = sign_in(web, ids["alex"], "5678").json["token"]
    assert "Remove PIN" in web.get(page + "/edit").text
    web.post(page + "/pin", data={"pin": "", "remove": "1"})
    assert view(web, second).status_code == 401
    assert "no PIN yet" in web.get(page + "/edit").text


def test_deleted_member_is_signed_out(web, ids):
    token = sign_in(web, ids["alex"], "1234", create=True).json["token"]
    web.post(f"/admin/members/{ids['alex']}/delete")
    assert view(web, token).status_code == 401
    assert sign_in(web, ids["alex"], "1234").status_code == 404


def test_admin_token_expires(web, monkeypatch):
    token = sign_in(web, "admin", "9999").json["token"]
    assert view(web, token).status_code == 200
    monkeypatch.setattr(auth, "ADMIN_TOKEN_SECONDS", -1)
    assert view(web, token).status_code == 401


def test_too_many_wrong_pins(web, ids):
    for who in ("alex", "blair"):
        sign_in(web, ids[who], "1234", create=True)
    for _ in range(auth.MAX_FAILURES):
        assert sign_in(web, ids["alex"], "0000").json["error"] == "Wrong PIN."
    assert "Too many" in sign_in(web, ids["alex"], "1234").json["error"]
    assert sign_in(web, ids["blair"], "1234").status_code == 200               # others aren't affected


def test_only_the_admin_sets_pins(dev_app, ids):
    assert dev_app.test_client().post(f"/admin/members/{ids['alex']}/admin", data={"on": "on"}).status_code == 302
    assert dev_app.test_client().post(f"/admin/members/{ids['alex']}/pin", data={"pin": "1234"}).status_code == 302
    with dev_app.test_request_context():
        assert models.get_member(ids["alex"])["pin_hash"] is None


@pytest.mark.parametrize("kwargs", [{"data": {"who": "1", "pin": "1234"}}, {"json": [1]},
                                    {"json": {"who": 1}}, {"json": {"who": None, "pin": "1234"}},
                                    {"json": {"who": 1, "pin": 1234}}])
def test_bad_sign_in(web, kwargs):
    assert web.post("/chores/sign-in", **kwargs).status_code == 400


def test_no_admin_button_before_setup(dev_app):
    client = dev_app.test_client()
    assert 'data-who="admin"' not in client.get("/chores").text
    assert sign_in(client, "admin", "1234").status_code == 404
