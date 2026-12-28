"""Members' pictures: reading uploads, who can change them, and where they show up."""

import io
from datetime import date

import pytest
from PIL import Image

from app import avatars, models

D = date(2026, 12, 9)
Q = f"?date={D}"


def picture(fmt="JPEG", size=(600, 400), color=(200, 30, 30), mode="RGB", **save):
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, fmt, **save)
    return out.getvalue()


def opened(data):
    return Image.open(io.BytesIO(data))


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_becomes_a_small_square_jpeg(fmt):
    img = opened(avatars.make_avatar(io.BytesIO(picture(fmt, (3000, 1200)))))
    assert (img.format, img.size, img.mode) == ("JPEG", (256, 256), "RGB")


def test_crops_the_middle_and_turns_it_upright():
    img = Image.new("RGB", (900, 300), "blue")
    img.paste("red", (300, 0, 600, 300))
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6                                   # taken with the phone on its side
    exif[0x8825] = {1: "N"}                            # where it was taken
    img.save(out, "JPEG", exif=exif)
    result = opened(avatars.make_avatar(io.BytesIO(out.getvalue())))
    for spot in ((8, 128), (128, 8), (128, 248)):
        r, _, b = result.getpixel(spot)
        assert r > 200 and b < 60
    assert not result.getexif()                        # no location or camera details kept

    img = Image.new("RGB", (400, 400), "blue")
    img.paste("red", (0, 0, 400, 200))                 # red along the top edge as stored
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6
    img.save(out, "JPEG", exif=exif)
    result = opened(avatars.make_avatar(io.BytesIO(out.getvalue())))
    assert result.getpixel((240, 128))[0] > 200 and result.getpixel((16, 128))[2] > 200


def test_see_through_parts_become_white():
    img = opened(avatars.make_avatar(io.BytesIO(picture("PNG", mode="RGBA", color=(0, 0, 0, 0)))))
    assert min(img.getpixel((128, 128))) > 250


@pytest.mark.parametrize("data", [b"", b"not a picture", picture()[:200], picture("GIF")])
def test_unreadable_files(data):
    with pytest.raises(avatars.AvatarError, match="Couldn't read"):
        avatars.make_avatar(io.BytesIO(data))


def test_limits(monkeypatch):
    monkeypatch.setattr(avatars, "MAX_PIXELS", 1000)
    with pytest.raises(avatars.AvatarError, match="too many pixels"):
        avatars.make_avatar(io.BytesIO(picture("PNG")))
    monkeypatch.setattr(avatars, "MAX_UPLOAD_BYTES", 100)
    with pytest.raises(avatars.AvatarError, match="too large"):
        avatars.make_avatar(io.BytesIO(picture()))


@pytest.fixture
def ids(dev_app):
    with dev_app.test_request_context():
        a = models.create_member("Alex", "#e6194b")
        b = models.create_member("Blair", "#000075")
        models.create_dated_chores("Rake", [a, b], [D])
        models.set_stats_on_display(True)
    return a, b


@pytest.fixture
def web(dev_app):
    client = dev_app.test_client()
    client.post("/admin/setup", data={"pin": "9999", "confirm": "9999"})
    return client


def sign_in(web, who, pin="1234", create=True):
    token = web.post("/chores/sign-in", json={"who": who, "pin": pin, "create": create}).json["token"]
    return {"Authorization": f"Bearer {token}"}


def test_a_member_sets_and_removes_their_own(web, ids):
    alex, blair = ids
    phone = sign_in(web, alex)
    assert "Choose a photo" in web.get("/chores/view" + Q, headers=phone).text
    assert web.post("/chores/picture", headers=phone, data=picture()).status_code == 204

    data = web.get("/api/display" + Q).json
    people = {m["name"]: m["avatar"] for m in data["chores"][0]["members"]}
    assert people["Blair"] is None and people["Alex"].startswith(f"/avatars/{alex}.jpg?v=")
    assert {s["name"]: s["avatar"] for s in data["chore_stats"]} == people
    resp = web.get(people["Alex"])
    assert resp.mimetype == "image/jpeg" and opened(resp.data).size == (256, 256)
    assert people["Alex"] in web.get("/chores/view" + Q, headers=phone).text

    web.post("/chores/picture", headers=phone, data=picture())       # even the same photo
    changed = web.get("/api/chores" + Q).json["chores"][0]["members"][0]["avatar"]
    assert changed and changed != people["Alex"]                # a new address, so it isn't cached

    bad = web.post("/chores/picture", headers=phone, data=b"nope")
    assert bad.status_code == 400 and "Couldn't read" in bad.json["error"]
    assert web.get("/api/chores" + Q).json["chores"][0]["members"][0]["avatar"] == changed   # kept

    assert web.delete("/chores/picture", headers=phone).status_code == 204
    assert web.get(changed).status_code == 404
    assert web.get("/api/chores" + Q).json["chores"][0]["members"][0]["avatar"] is None


def test_needs_a_signed_in_member(web, ids):
    assert web.post("/chores/picture", data=picture()).status_code == 401
    assert web.delete("/chores/picture").status_code == 401
    admin = sign_in(web, "admin", "9999", create=False)
    assert web.post("/chores/picture", headers=admin, data=picture()).status_code == 403
    assert "Your Picture" not in web.get("/chores/view" + Q, headers=admin).text


def test_admin_sets_and_removes_anyones(web, dev_app, ids):
    alex, _ = ids
    url = f"/admin/members/{alex}/picture"

    def send(**data):
        return web.post(url, data=data, follow_redirects=True).text

    assert "Choose a picture first" in send()
    assert "read that picture" in send(picture=(io.BytesIO(b"nope"), "a.jpg"))
    html = send(picture=(io.BytesIO(picture("PNG")), "a.png"))
    assert "Saved Alex" in html and f"/avatars/{alex}.jpg?v=" in html and "Remove picture" in html
    html = send(remove="1")
    assert "Removed Alex" in html and "/avatars/" not in html
    assert web.post("/admin/members/999/picture").status_code == 404
    assert dev_app.test_client().post(url).status_code == 302


def test_deleting_a_member_deletes_their_picture(dev_app, ids):
    alex, _ = ids
    with dev_app.test_request_context():
        models.set_avatar(alex, avatars.make_avatar(io.BytesIO(picture())))
        models.delete_member(alex, D)
        assert models.get_avatar(alex) is None
