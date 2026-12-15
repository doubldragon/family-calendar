"""Photo slideshow: album links, iCloud/Google readers, syncing, admin Photos page, display API."""

import io
import json

import pytest
import requests
from PIL import Image

from app import photos
from app.db import connect, migrate


def jpeg_bytes(w=2400, h=1600, color=(200, 80, 40)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return buf.getvalue()


class FakeResponse:
    def __init__(self, status=200, payload=None, text="", content=b"", url="", headers=None):
        self.status_code = status
        self._payload = payload
        self.text = text
        self.content = content
        self.url = url
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    def iter_content(self, size):
        for i in range(0, len(self.content), size):
            yield self.content[i:i + size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    migrate(c)
    return c


# --- Links ---------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("https://www.icloud.com/sharedalbum/#B0aGWZuqDGMbLDQ", ("icloud", "https://www.icloud.com/sharedalbum/#B0aGWZuqDGMbLDQ")),
    ("  www.icloud.com/sharedalbum/#B0aGWZuqDGMbLDQ;ABC  ", ("icloud", "https://www.icloud.com/sharedalbum/#B0aGWZuqDGMbLDQ")),
    ("https://www.icloud.com/sharedalbum/en-us/#B0aGWZuqDGMbLDQ", ("icloud", "https://www.icloud.com/sharedalbum/#B0aGWZuqDGMbLDQ")),
    ("https://photos.icloud.com/shared/album/0b5pmVVb3jv9g0s71KCuZqLNw",
     ("icloud", "https://photos.icloud.com/shared/album/0b5pmVVb3jv9g0s71KCuZqLNw")),       # iOS 27+
    (" photos.icloud.com/shared/album/0b5pmVVb3jv9g0s71KCuZqLNw/?ref=x ",
     ("icloud", "https://photos.icloud.com/shared/album/0b5pmVVb3jv9g0s71KCuZqLNw")),
    ("https://www.icloud.com/shared/album/0b5pmVVb3jv9g0s71KCuZqLNw",
     ("icloud", "https://photos.icloud.com/shared/album/0b5pmVVb3jv9g0s71KCuZqLNw")),
    ("https://photos.app.goo.gl/AbCdEf123?foo", ("google", "https://photos.app.goo.gl/AbCdEf123")),
    ("https://photos.google.com/share/AF1Qip?key=xyz", ("google", "https://photos.google.com/share/AF1Qip?key=xyz")),
])
def test_detect_accepts_album_links(raw, expected):
    assert photos.detect(raw) == expected


@pytest.mark.parametrize("raw, message", [
    ("", "Paste"),
    ("https://www.icloud.com/sharedalbum/", "missing the part"),
    ("https://share.icloud.com/photos/0abc", "isn't a shared album"),
    ("https://photos.icloud.com/shared/albums", "isn't a shared album"),
    ("https://photos.google.com/album/AF1Qip", "private address"),
    ("https://example.com/pics", "iCloud Shared Album link"),
])
def test_detect_rejects_with_advice(raw, message):
    with pytest.raises(photos.AlbumError, match=message):
        photos.detect(raw)


def test_icloud_server_partition():
    # Tokens not starting with "A" use characters 2-3 as a base-62 number.
    assert photos.icloud_base("B0z5qAGN1JIFd3y").startswith("https://p61-sharedstreams.icloud.com/B0z5qAGN1JIFd3y/")
    assert photos.icloud_base("B1A5qAGN1JIFd3y").startswith("https://p72-sharedstreams.icloud.com/")
    assert photos.icloud_base("A5abc").startswith("https://p05-sharedstreams.icloud.com/")


# --- iCloud reader ---------------------------------------------------------------

WEBSTREAM = {
    "streamName": "Family favorites",
    "photos": [
        {"photoGuid": "G1", "dateCreated": "2026-06-01T10:00:00Z", "derivatives": {
            "342": {"checksum": "small1", "width": "342", "height": "228"},
            "2049": {"checksum": "big1", "width": "2049", "height": "1366"},
            "4032": {"checksum": "huge1", "width": "4032", "height": "3024"}}},
        {"photoGuid": "G2", "dateCreated": "2026-07-01T10:00:00Z", "derivatives": {
            "342": {"checksum": "small2", "width": "342", "height": "456"}}},
        {"photoGuid": "V1", "mediaAssetType": "video", "derivatives": {
            "720p": {"checksum": "vid", "width": "1280", "height": "720"}}},
    ],
}


def test_list_icloud_follows_redirect_and_skips_videos(monkeypatch):
    calls = []

    def post(url, data=None, **kwargs):
        calls.append((url, json.loads(data)))
        if url.endswith("webstream") and "p61-" in url:
            return FakeResponse(330, {"X-Apple-MMe-Host": "p123-sharedstreams.icloud.com"})
        if url.endswith("webstream"):
            return FakeResponse(200, WEBSTREAM)
        return FakeResponse(200, {"items": {
            "big1": {"url_location": "cvws.icloud-content.com", "url_path": "/S/big1.jpg"},
            "small2": {"url_location": "cvws.icloud-content.com", "url_path": "/S/small2.jpg"}}})
    monkeypatch.setattr(photos.requests, "post", post)

    listing = photos.list_icloud("https://www.icloud.com/sharedalbum/#B0z5qAGN1JIFd3y")
    assert listing["title"] == "Family favorites"
    assert listing["skipped_videos"] == 1
    by_id = {it["id"]: it for it in listing["items"]}
    assert by_id["G1"]["key"] == "big1"            # smallest version that's big enough
    assert by_id["G2"]["key"] == "small2"          # only version available
    assert by_id["G1"]["taken_at"] == "2026-06-01T10:00:00"
    assert calls[1][0].startswith("https://p123-sharedstreams.icloud.com/B0z5qAGN1JIFd3y/")
    assert listing["server"] == "https://p123-sharedstreams.icloud.com/B0z5qAGN1JIFd3y/sharedstreams/"

    url = photos.icloud_asset_url(listing["server"], "G1", "big1")
    assert url == "https://cvws.icloud-content.com/S/big1.jpg"
    assert calls[-1][1] == {"photoGuids": ["G1"]} and "p123-" in calls[-1][0]
    assert photos.icloud_asset_url(listing["server"], "G1", "unknown-checksum") is None


def test_list_icloud_errors(monkeypatch):
    monkeypatch.setattr(photos.requests, "post", lambda *a, **k: FakeResponse(404))
    with pytest.raises(photos.AlbumError, match="Public Website"):
        photos.list_icloud("https://www.icloud.com/sharedalbum/#B0z5qAGN1JIFd3y")

    monkeypatch.setattr(photos.requests, "post", lambda *a, **k: FakeResponse(330, {"X-Apple-MMe-Host": "evil.example.com"}))
    with pytest.raises(photos.AlbumError, match="unexpected redirect"):
        photos.list_icloud("https://www.icloud.com/sharedalbum/#B0z5qAGN1JIFd3y")

    import requests
    def boom(*a, **k):
        raise requests.ConnectionError()
    monkeypatch.setattr(photos.requests, "post", boom)
    with pytest.raises(photos.AlbumError, match="Couldn't reach iCloud"):
        photos.list_icloud("https://www.icloud.com/sharedalbum/#B0z5qAGN1JIFd3y")


# --- iCloud reader, iOS 27+ links (CloudKit) ------------------------------------------

SHARED_LINK = "https://photos.icloud.com/shared/album/0b5pmVVb3jv9g0s71KCuZqLNw"
PARTITION = "https://p163-ckdatabasews.icloud.com:443"
ZONE = {"zoneName": "SharedCollection-1", "ownerRecordName": "_owner", "zoneType": "REGULAR_CUSTOM_ZONE"}
RESOLVED = {"results": [{
    "zoneID": ZONE,
    "share": {"fields": {"cloudkit.title": {"value": " Family Calendar ", "type": "STRING"}}},
    "ownerIdentity": {"nameComponents": {"givenName": "Someone"}},
    "anonymousPublicAccess": {"token": "TOKEN", "tokenTTL": 1200000, "databasePartition": PARTITION},
}]}


def ck_master(name, item_type="public.jpeg", med=True):
    fields = {"itemType": {"value": item_type}, "originalCreationDate": {"value": 1700000000000}}
    if med:
        fields["resJPEGMedRes"] = {"value": {"downloadURL": f"https://cvws.icloud-content.com/B/{name}/${{f}}?o=1"}}
    return {"recordName": name, "recordType": "CPLMaster", "fields": fields}


def ck_asset(name, master, ms, **extra):
    fields = {"masterRef": {"value": {"recordName": master}}, "assetDate": {"value": ms}, **extra}
    return {"recordName": name, "recordType": "CPLAsset", "fields": fields}


def fake_cloudkit(monkeypatch, pages, lookup=None):
    calls = []

    def post(url, data=None, **kwargs):
        body = json.loads(data)
        calls.append((url, body))
        if "/public/records/resolve" in url:
            return FakeResponse(200, RESOLVED)
        if "/records/query" in url:
            page = pages[len([c for c in calls if "/records/query" in c[0]]) - 1]
            return FakeResponse(200, page)
        return FakeResponse(200, {"records": lookup or []})
    monkeypatch.setattr(photos.requests, "post", post)
    return calls


def test_list_icloud_shared_pages_pairs_and_skips_videos(monkeypatch):
    pages = [
        {"records": [ck_master("M1"), ck_master("M2", "public.heic"), ck_asset("A1", "M1", 1767225600000)],
         "continuationMarker": "next"},
        {"records": [ck_master("MV", "com.apple.quicktime-movie"), ck_asset("A2", "M2", 1767139200000),
                     ck_asset("AV", "MV", 1767000000000), ck_asset("A9", "missing", 1766000000000)]},
    ]
    calls = fake_cloudkit(monkeypatch, pages)
    listing = photos.list_album("icloud", SHARED_LINK)

    assert listing["title"] == "Family Calendar" and listing["skipped_videos"] == 1
    assert listing["server"] is None
    assert listing["items"] == [
        {"id": "A1", "taken_at": "2026-01-01T00:00:00", "key": "M1"},
        {"id": "A2", "taken_at": "2025-12-31T00:00:00", "key": "M2"},
    ]
    resolve_url, resolve_body = calls[0]
    assert resolve_body == {"shortGUIDs": [{"value": "0b5pmVVb3jv9g0s71KCuZqLNw"}]}
    query_url, query_body = calls[1]
    assert query_url.startswith(PARTITION + "/database/1/com.apple.photos.cloud/production/shared/records/query?")
    assert "publicAccessAuthToken=TOKEN" in query_url and "sharing_url_key=0b5pmVVb3jv9g0s71KCuZqLNw" in query_url
    assert query_body["zoneID"] == ZONE and "continuationMarker" not in query_body
    assert calls[2][1]["continuationMarker"] == "next"
    assert "Someone" not in json.dumps(listing)        # owner details aren't kept


def test_icloud_shared_image_url_prefers_edited_version(monkeypatch):
    edited = ck_asset("A1", "M1", 1, resJPEGMedRes={"value": {"downloadURL": "https://cvws.icloud-content.com/B/edit/${f}"}})
    calls = fake_cloudkit(monkeypatch, [], lookup=[edited, ck_master("M1")])
    assert photos.icloud_shared_image_url("0b5pmVVb3jv9g0s71KCuZqLNw", "A1", "M1") == \
        "https://cvws.icloud-content.com/B/edit/photo.jpg"
    assert calls[-1][1]["records"] == [{"recordName": "A1"}, {"recordName": "M1"}]

    fake_cloudkit(monkeypatch, [], lookup=[ck_asset("A1", "M1", 1), ck_master("M1")])
    assert photos.icloud_shared_image_url("x" * 25, "A1", "M1") == "https://cvws.icloud-content.com/B/M1/photo.jpg?o=1"

    fake_cloudkit(monkeypatch, [], lookup=[ck_asset("A1", "M1", 1), ck_master("M1", med=False)])
    assert photos.icloud_shared_image_url("x" * 25, "A1", "M1") is None


def ck_small_master(name, original_type, large=False):
    """A small photo as iCloud stores it: no medium version, just the original (+ thumbnail)."""
    m = ck_master(name, original_type, med=False)
    link = lambda kind: {"value": {"downloadURL": f"https://cvws.icloud-content.com/B/{name}-{kind}/${{f}}"}}
    m["fields"].update(resOriginalRes=link("orig"), resOriginalFileType={"value": original_type},
                       resJPEGThumbRes=link("thumb"))
    if large:
        m["fields"]["resJPEGLargeRes"] = link("large")
    return m


@pytest.mark.parametrize("master, expected", [
    (ck_small_master("M1", "public.jpeg"), "https://cvws.icloud-content.com/B/M1-orig/photo.jpg"),
    (ck_small_master("M1", "public.png", large=True), "https://cvws.icloud-content.com/B/M1-large/photo.jpg"),
    (ck_small_master("M1", "public.png"), "https://cvws.icloud-content.com/B/M1-orig/photo.jpg"),
    (ck_small_master("M1", "public.heic"), None),       # can't read HEIC; the thumbnail is too small
])
def test_icloud_shared_image_url_small_photos(monkeypatch, master, expected):
    fake_cloudkit(monkeypatch, [], lookup=[ck_asset("A1", "M1", 1), master])
    assert photos.icloud_shared_image_url("x" * 25, "A1", "M1") == expected


def test_icloud_shared_errors(monkeypatch):
    not_found = {"results": [{"reason": "Cannot resolve shortGUID", "serverErrorCode": "NOT_FOUND"}]}
    monkeypatch.setattr(photos.requests, "post", lambda *a, **k: FakeResponse(200, not_found))
    with pytest.raises(photos.AlbumError, match="isn't public"):
        photos.list_album("icloud", SHARED_LINK)

    bad_host = json.loads(json.dumps(RESOLVED))
    bad_host["results"][0]["anonymousPublicAccess"]["databasePartition"] = "https://evil.example.com"
    monkeypatch.setattr(photos.requests, "post", lambda *a, **k: FakeResponse(200, bad_host))
    with pytest.raises(photos.AlbumError, match="unreadable"):
        photos.list_album("icloud", SHARED_LINK)

    monkeypatch.setattr(photos.requests, "post", lambda *a, **k: FakeResponse(500))
    with pytest.raises(photos.AlbumError, match="error \\(500\\)"):
        photos.list_album("icloud", SHARED_LINK)


def test_icloud_shared_album_downloads_on_demand(conn, tmp_path, monkeypatch):
    pages = [{"records": [ck_master("M1"), ck_asset("A1", "M1", 1767225600000)]}]
    fake_cloudkit(monkeypatch, pages, lookup=[ck_asset("A1", "M1", 1), ck_master("M1")])
    downloads = []

    def download(url, dest):
        downloads.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(jpeg_bytes(40, 30))
        return (40, 30)
    monkeypatch.setattr(photos, "download_image", download)

    aid = photos.create_album(conn, "Fam", SHARED_LINK, "icloud")
    assert photos.sync_album(conn, aid, tmp_path)["added"] == 1
    assert downloads == []                                     # listing only
    pid = photos.for_display(conn)[0]["id"]
    assert photos.get_photo(conn, pid, tmp_path).is_file()
    assert downloads == ["https://cvws.icloud-content.com/B/M1/photo.jpg?o=1"]


# --- Google reader ---------------------------------------------------------------

def google_page(entries, title="Beach trip"):
    owner = json.dumps([None, [["https://lh3.googleusercontent.com/a/owner", 128, 128]]])
    album = json.dumps([None, entries, None])
    return (f'<html><head><meta property="og:title" content="{title} - Google Photos"></head><body>'
            f"<script>AF_initDataCallback({{key: 'ds:0', hash: '1', data:{owner}, sideChannel: {{}}}});</script>"
            f"<script>AF_initDataCallback({{key: 'ds:1', hash: '2', data:{album}, sideChannel: {{}}}});</script>"
            "</body></html>")


GOOGLE_ENTRIES = [
    ["P1", ["https://lh3.googleusercontent.com/pw/AAA", 4032, 3024], 1717236000000, "x", 0, 1717236000000],
    ["P2", ["https://lh3.googleusercontent.com/pw/BBB", 3024, 4032], 1719828000000, "x", 0, 1719828000000],
    ["V1", ["https://lh3.googleusercontent.com/pw/VVV", 1920, 1080], 1719828000000, "x", 0, 1, None,
     {"76647426": [None, 12000]}],
]


def test_list_google(monkeypatch):
    seen = {}

    def get(url, headers=None, **kwargs):
        seen["ua"] = headers["User-Agent"]
        return FakeResponse(200, text=google_page(GOOGLE_ENTRIES, "Beach &amp; pool"),
                            url="https://photos.google.com/share/AF1Qip?key=x")
    monkeypatch.setattr(photos.requests, "get", get)
    listing = photos.list_google("https://photos.app.goo.gl/AbC")
    assert listing["title"] == "Beach & pool"
    assert [it["id"] for it in listing["items"]] == ["P1", "P2"]   # owner avatar block ignored
    assert listing["skipped_videos"] == 1
    assert listing["items"][0]["taken_at"] == "2024-06-01T10:00:00"
    assert photos.google_image_url(listing["items"][0]["key"]) == "https://lh3.googleusercontent.com/pw/AAA=w1280-h1280"
    assert "Mozilla" in seen["ua"]


def test_list_google_errors(monkeypatch):
    monkeypatch.setattr(photos.requests, "get", lambda *a, **k: FakeResponse(
        200, text="<html>Sign in</html>", url="https://accounts.google.com/signin"))
    with pytest.raises(photos.AlbumError, match="sign-in"):
        photos.list_google("https://photos.app.goo.gl/AbC")
    monkeypatch.setattr(photos.requests, "get", lambda *a, **k: FakeResponse(
        200, text="<html>changed layout</html>", url="https://photos.google.com/share/x"))
    with pytest.raises(photos.AlbumError, match="Couldn't find any photos"):
        photos.list_google("https://photos.app.goo.gl/AbC")


# --- Downloading -------------------------------------------------------------------

@pytest.mark.parametrize("response, unreachable", [
    (requests.ConnectionError("no route"), True),
    (requests.Timeout("slow"), True),
    (FakeResponse(503), True),
    (FakeResponse(429), True),
    (FakeResponse(404), False),
    (FakeResponse(403), False),
    (FakeResponse(200, content=b"<html>nope</html>"), False),
])
def test_download_failures_say_whether_the_service_was_reachable(monkeypatch, tmp_path, response, unreachable):
    def get(*a, **k):
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(photos.requests, "get", get)
    with pytest.raises(photos.AlbumError) as info:
        photos.download_image("https://x/y.jpg", tmp_path / "p.jpg")
    assert isinstance(info.value, photos.AlbumUnreachable) is unreachable


def test_album_service_errors_say_whether_it_was_reachable(monkeypatch):
    monkeypatch.setattr(photos.requests, "post", lambda *a, **k: FakeResponse(502, {}))
    with pytest.raises(photos.AlbumUnreachable):
        photos.list_album("icloud", SHARED_LINK)
    monkeypatch.setattr(photos.requests, "post", lambda *a, **k: FakeResponse(400, {}))
    with pytest.raises(photos.AlbumError) as info:
        photos.list_album("icloud", SHARED_LINK)
    assert not isinstance(info.value, photos.AlbumUnreachable)

def test_download_shrinks_to_fit(monkeypatch, tmp_path):
    monkeypatch.setattr(photos.requests, "get", lambda *a, **k: FakeResponse(200, content=jpeg_bytes(4000, 1000)))
    size = photos.download_image("https://x/y.jpg", tmp_path / "a" / "p.jpg")
    assert size == (1280, 320)
    with Image.open(tmp_path / "a" / "p.jpg") as img:
        assert img.size == (1280, 320) and img.format == "JPEG"


def test_download_rejects_non_images(monkeypatch, tmp_path):
    monkeypatch.setattr(photos.requests, "get", lambda *a, **k: FakeResponse(200, content=b"<html>nope</html>"))
    with pytest.raises(photos.AlbumError, match="Not a readable image"):
        photos.download_image("https://x/y.jpg", tmp_path / "p.jpg")
    assert not (tmp_path / "p.jpg").exists()


# --- Sync and on-demand fetching ------------------------------------------------------

@pytest.fixture
def fake_album(monkeypatch):
    """Replace the network: an album whose contents (and connectivity) the test controls."""
    state = {"ids": ["a", "b", "c"], "error": None, "offline": False, "broken": set(), "downloads": []}

    def list_album(provider, url):
        if state["error"]:
            raise photos.AlbumError(state["error"])
        items = [{"id": i, "taken_at": f"2026-01-0{n + 1}T00:00:00", "key": f"https://img/{i}"}
                 for n, i in enumerate(state["ids"])]
        return {"title": "T", "items": items, "skipped_videos": 1, "server": None}

    def download(url, dest):
        if state["offline"]:
            raise photos.AlbumUnreachable("Download failed (ConnectionError).")
        if url.split("=")[0] in state["broken"]:
            raise photos.AlbumError("Not a readable image (UnidentifiedImageError).")
        state["downloads"].append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(jpeg_bytes(40, 30))
        return (40, 30)

    monkeypatch.setattr(photos, "list_album", list_album)
    monkeypatch.setattr(photos, "download_image", download)
    return state


def google_album(conn):
    return photos.create_album(conn, "Fam", "https://photos.app.goo.gl/x", "google")


def test_sync_stores_list_without_downloading(conn, tmp_path, fake_album):
    root = tmp_path / "photos"
    aid = google_album(conn)
    assert photos.sync_album(conn, aid, root) == {"added": 3, "removed": 0, "error": None}
    assert fake_album["downloads"] == [] and not root.exists()
    album = photos.get_album(conn, aid)
    assert (album["photo_count"], album["cached_count"], album["remote_count"], album["skipped_videos"]) == (3, 0, 3, 1)
    assert [p["cached"] for p in photos.for_display(conn)] == [False, False, False]

    fake_album["ids"] = ["b", "c", "d"]
    assert photos.sync_album(conn, aid, root) == {"added": 1, "removed": 1, "error": None}

    fake_album["error"] = "Google Photos returned an error (503)."
    assert photos.sync_album(conn, aid, root)["error"] == "Google Photos returned an error (503)."
    assert photos.get_album(conn, aid)["photo_count"] == 3        # list kept
    assert photos.get_album(conn, aid)["last_error"]


def test_photo_downloaded_on_first_request_then_cached(conn, tmp_path, fake_album):
    root = tmp_path / "photos"
    aid = google_album(conn)
    photos.sync_album(conn, aid, root)
    pid = photos.for_display(conn)[0]["id"]
    path = photos.get_photo(conn, pid, root)
    assert path.is_file() and fake_album["downloads"] == ["https://img/c=w1280-h1280"]   # newest first
    assert photos.get_photo(conn, pid, root) == path
    assert len(fake_album["downloads"]) == 1                      # second time from the cache
    assert photos.for_display(conn)[0]["cached"] is True
    assert photos.get_photo(conn, 9999, root) is None


def test_cache_keeps_most_recent_and_survives_outage(conn, tmp_path, fake_album, monkeypatch):
    monkeypatch.setattr(photos, "CACHE_SIZE", 2)
    root = tmp_path / "photos"
    aid = google_album(conn)
    fake_album["ids"] = ["a", "b", "c", "d"]
    photos.sync_album(conn, aid, root)
    ids = [p["id"] for p in photos.for_display(conn)]
    for pid in ids[:3]:
        photos.get_photo(conn, pid, root)
    cached = [p["id"] for p in photos.for_display(conn) if p["cached"]]
    assert sorted(cached) == sorted(ids[1:3])                     # oldest-shown dropped
    assert len(list((root / str(aid)).glob("*.jpg"))) == 2

    fake_album["offline"] = True
    with pytest.raises(photos.AlbumError):
        photos.get_photo(conn, ids[3], root)
    # The failed download didn't evict anything; cached photos still serve offline.
    assert photos.get_photo(conn, ids[1], root).is_file()
    assert sorted(p["id"] for p in photos.for_display(conn) if p["cached"]) == sorted(ids[1:3])


def test_icloud_source_url_rediscovers_server(conn, tmp_path, fake_album, monkeypatch):
    aid = photos.create_album(conn, "Fam", "https://www.icloud.com/sharedalbum/#B0z5qAGN1JIFd3y", "icloud")
    photos.sync_album(conn, aid, tmp_path)
    asked = []

    def asset_url(base, guid, checksum):
        asked.append(base)
        return "https://cvws.icloud-content.com/x.jpg" if base == "https://new/" else None
    monkeypatch.setattr(photos, "icloud_asset_url", asset_url)
    monkeypatch.setattr(photos, "_icloud_webstream", lambda token: ("https://new/", {}))
    with conn:
        conn.execute("UPDATE photo_albums SET server = 'https://old/'")
    pid = photos.for_display(conn)[0]["id"]
    photos.get_photo(conn, pid, tmp_path)
    assert asked == ["https://old/", "https://new/"]
    assert photos.get_album(conn, aid)["server"] == "https://new/"
    assert fake_album["downloads"] == ["https://cvws.icloud-content.com/x.jpg"]


def test_hidden_albums_and_deletion(conn, tmp_path, fake_album):
    root = tmp_path / "photos"
    aid = google_album(conn)
    photos.sync_album(conn, aid, root)
    photos.get_photo(conn, photos.for_display(conn)[0]["id"], root)
    photos.update_album(conn, aid, "Fam", "https://photos.app.goo.gl/x", "google", False, root)
    assert photos.for_display(conn) == []
    photos.update_album(conn, aid, "Fam", "https://photos.app.goo.gl/y", "google", True, root)   # new link
    assert photos.get_album(conn, aid)["photo_count"] == 0 and not (root / str(aid)).exists()
    photos.sync_album(conn, aid, root)
    photos.get_photo(conn, photos.for_display(conn)[0]["id"], root)
    photos.delete_album(conn, aid, root)
    assert not (root / str(aid)).exists()
    assert conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 0


def test_interval_setting(conn):
    assert photos.get_interval_minutes(conn) == 10
    photos.set_interval_minutes(conn, 3)
    assert photos.get_interval_minutes(conn) == 3
    with pytest.raises(ValueError):
        photos.set_interval_minutes(conn, 0)


def test_migration_keeps_existing_photo_rows(tmp_path):
    from app import db
    c = connect(tmp_path / "old.db")
    for n, sql in enumerate(db.MIGRATIONS[:4], start=1):
        c.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {n};\nCOMMIT;")
    c.execute("INSERT INTO photo_albums (id, name, url, provider) VALUES (1, 'A', 'u', 'google')")
    c.execute("INSERT INTO photos (id, album_id, remote_id, filename) VALUES (7, 1, 'r', 'f.jpg')")
    c.commit()
    migrate(c)
    row = c.execute("SELECT * FROM photos").fetchone()
    assert (row["id"], row["filename"], row["key"], row["last_used"]) == (7, "f.jpg", "", None)


# --- Admin page and display ---------------------------------------------------------

ICLOUD_LINK = "https://www.icloud.com/sharedalbum/#B0z5qAGN1JIFd3y"


def test_photos_page_requires_pin(client):
    assert client.get("/admin/photos").status_code == 302


def test_add_album_and_show_on_display(authed_client, fake_album):
    resp = authed_client.post("/admin/photos", data={"name": "Fam", "url": "https://photos.app.goo.gl/x"},
                              follow_redirects=True)
    assert b"Added Fam: 3 new photos." in resp.data
    assert b"3 photos \xc2\xb7 0 on the Pi" in resp.data and b"1 video skipped" in resp.data
    assert fake_album["downloads"] == []

    d = authed_client.get("/api/display").json
    assert d["photos"]["interval_seconds"] == 600
    items = d["photos"]["items"]
    assert len(items) == 3 and not any(i["cached"] for i in items)
    img = authed_client.get(items[0]["url"])
    assert img.status_code == 200 and img.mimetype == "image/jpeg"
    assert len(fake_album["downloads"]) == 1
    assert authed_client.get("/api/display").json["photos"]["items"][0]["cached"] is True
    assert authed_client.get("/photos/9999.jpg").status_code == 404

    fake_album["broken"] = {"https://img/b", "https://img/c"}       # this photo's problem: 422, skip it
    resp = authed_client.get(items[1]["url"])
    assert resp.status_code == 422 and b"Not a readable image" in resp.data

    fake_album["offline"] = True                                     # no internet: 503, use the cache
    assert authed_client.get(items[1]["url"]).status_code == 503
    assert authed_client.get(items[0]["url"]).status_code == 200     # cached one still works


def test_add_album_validation(authed_client, fake_album):
    resp = authed_client.post("/admin/photos", data={"name": "Fam", "url": "https://example.com/x"})
    assert b"iCloud Shared Album link" in resp.data
    resp = authed_client.post("/admin/photos", data={"name": "", "url": ICLOUD_LINK})
    assert b"Album name is required" in resp.data
    assert authed_client.get("/api/display").json["photos"]["items"] == []


def test_failed_album_still_saved(authed_client, fake_album):
    fake_album["error"] = "iCloud says this album doesn't exist or isn't public."
    resp = authed_client.post("/admin/photos", data={"name": "Fam", "url": ICLOUD_LINK}, follow_redirects=True)
    assert b"isn&#39;t public" in resp.data and b"Not loaded yet" in resp.data


def test_edit_refresh_delete_album(authed_client, fake_album, app):
    authed_client.post("/admin/photos", data={"name": "Fam", "url": ICLOUD_LINK})
    assert b"Edit Fam" in authed_client.get("/admin/photos/1/edit").data
    resp = authed_client.post("/admin/photos/1/edit", data={"name": "Family", "url": ICLOUD_LINK,
                              "enabled": ["0"]}, follow_redirects=True)
    assert b"Saved Family" in resp.data and b"hidden" in resp.data
    assert authed_client.get("/api/display").json["photos"]["items"] == []

    fake_album["ids"].append("d")
    resp = authed_client.post("/admin/photos/1/refresh", follow_redirects=True)
    assert b"Family: 1 new photo." in resp.data

    resp = authed_client.post("/admin/photos/1/delete", follow_redirects=True)
    assert b"Deleted Family" in resp.data
    assert not (app.config["DATA_DIR"] / "photos" / "1").exists()
    assert authed_client.get("/admin/photos/1/edit").status_code == 404


def test_interval_form(authed_client):
    resp = authed_client.post("/admin/photos/interval", data={"minutes": "2"}, follow_redirects=True)
    assert b"every 2 minutes" in resp.data
    assert authed_client.get("/api/display").json["photos"]["interval_seconds"] == 120
    resp = authed_client.post("/admin/photos/interval", data={"minutes": "abc"}, follow_redirects=True)
    assert b"whole number" in resp.data
    resp = authed_client.post("/admin/photos/interval", data={"minutes": "0"}, follow_redirects=True)
    assert b"Choose between 1 and 1440" in resp.data


def test_test_button(authed_client, fake_album):
    ok = authed_client.post("/admin/photos/test", data={"url": ICLOUD_LINK}).json
    assert ok == {"ok": True, "provider": "icloud", "title": "T", "count": 3, "skipped_videos": 1,
                  "capped": False, "max_photos": photos.MAX_PHOTOS}
    bad = authed_client.post("/admin/photos/test", data={"url": "nope"}).json
    assert bad["ok"] is False and "iCloud" in bad["error"]
