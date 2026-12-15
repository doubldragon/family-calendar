"""Photo slideshow from public shared albums: iCloud Shared Albums and Google Photos.

iCloud has two kinds of link: the classic www.icloud.com/sharedalbum/#<token> (the
"sharedstreams" service) and, from iOS 27, photos.icloud.com/shared/album/<id> (CloudKit).
Both are stored with provider "icloud"; the link's form decides which reader is used.

Neither service has an official API for this. Both readers use the same requests the
albums' public web pages make, so a change on Apple's or Google's side can break them.
When that happens the error shows on the admin Photos page.

Photos are fetched on demand. The hourly sync stores only each album's list of photos.
When the display asks for a photo that isn't cached, it is downloaded, shrunk to fit
MAX_SIDE and kept under <data dir>/photos/<album id>/. Only the CACHE_SIZE most recently
shown photos are kept, and older ones are deleted, but only after a new download succeeds.
So during an outage the cache stays intact and the display cycles through it.
Videos are skipped.
"""

import hashlib
import html as htmllib
import io
import json
import logging
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlparse

import requests
from PIL import Image, ImageOps

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 20
MAX_SIDE = 1280                      # px; the display's photo area is much smaller than this
MAX_PHOTOS = 5000                    # per album; the newest are kept
CACHE_SIZE = 30                      # photos kept on disk (about 5 hours of slideshow at 10 min)
MAX_DOWNLOAD_BYTES = 40 * 1024 * 1024
REFRESH_MINUTES = 60
DEFAULT_INTERVAL_MINUTES = 10
MIN_INTERVAL_MINUTES, MAX_INTERVAL_MINUTES = 1, 24 * 60
INTERVAL_KEY = "photo_interval_minutes"

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


class AlbumError(Exception):
    """A problem reading an album, with a message suitable for the admin page."""


class AlbumUnreachable(AlbumError):
    """The album's service couldn't be reached: no internet, a timeout, or the service
    itself failing (5xx, or asking us to slow down). Worth retrying later, unlike a problem
    with the album or one photo."""


def _http_error(service: str, status: int, what: str = "returned an error") -> AlbumError:
    cls = AlbumUnreachable if status >= 500 or status == 429 else AlbumError
    return cls(f"{service} {what} ({status}).")


# --- Links -------------------------------------------------------------------------

ICLOUD_HOSTS = {"www.icloud.com", "icloud.com"}
ICLOUD_SHARED_HOSTS = {"photos.icloud.com", "www.icloud.com", "icloud.com"}
_SHARED_ALBUM_PATH = re.compile(r"/shared/album/([A-Za-z0-9_-]{10,64})/?$")
GOOGLE_SHORT_HOSTS = {"photos.app.goo.gl", "goo.gl"}
GOOGLE_HOSTS = {"photos.google.com"}


def detect(url: str) -> tuple[str, str]:
    """Pasted link -> (provider, cleaned link). Raises AlbumError with advice if unusable."""
    url = (url or "").strip()
    if not url:
        raise AlbumError("Paste a shared album link.")
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()

    shared_id = icloud_shared_id(url)
    if shared_id:                                                        # iOS 27+ link
        return "icloud", f"https://photos.icloud.com/shared/album/{shared_id}"
    if host in ICLOUD_HOSTS and parsed.path.startswith("/sharedalbum"):   # also /sharedalbum/en-us/
        token = re.match(r"[A-Za-z0-9]*", parsed.fragment or "").group(0)
        if len(token) < 3:
            raise AlbumError("That iCloud link is missing the part after “#”. Copy the whole link.")
        return "icloud", f"https://www.icloud.com/sharedalbum/#{token}"
    if host == "share.icloud.com" or host.endswith(".icloud.com") or host in ICLOUD_HOSTS:
        raise AlbumError("That iCloud link isn't a shared album. Use a Shared Album with "
                         "Public Website turned on; its link starts with https://photos.icloud.com/shared/album/ "
                         "or https://www.icloud.com/sharedalbum/.")

    if host in GOOGLE_SHORT_HOSTS:
        return "google", f"https://{host}{parsed.path}"
    if host in GOOGLE_HOSTS:
        if parsed.path.startswith("/share/"):
            return "google", url
        raise AlbumError("That's the album's private address. In Google Photos, open the album, "
                         "choose Share → Create link, and paste that link.")

    raise AlbumError("Paste an iCloud Shared Album link (photos.icloud.com/shared/album/… or "
                     "www.icloud.com/sharedalbum/…) "
                     "or a Google Photos shared album link (photos.app.goo.gl/…).")


def display_url(url: str) -> str:
    return url.split("://", 1)[-1]


# --- iCloud ------------------------------------------------------------------------

_B62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
ICLOUD_HEADERS = {
    "Origin": "https://www.icloud.com",
    "Referer": "https://www.icloud.com/sharedalbum/",
    "User-Agent": BROWSER_UA,
    "Content-Type": "text/plain",
    "Accept": "*/*",
}
ICLOUD_BATCH = 25


def _b62(text: str) -> int:
    n = 0
    for ch in text:
        n = n * 62 + _B62.index(ch)
    return n


def icloud_base(token: str) -> str:
    """Each album lives on one of Apple's servers; the token says which."""
    partition = _b62(token[1]) if token[0] == "A" else _b62(token[1:3])
    return f"https://p{partition:02d}-sharedstreams.icloud.com/{token}/sharedstreams/"


def _icloud_post(base, endpoint, body):
    try:
        resp = requests.post(base + endpoint, data=json.dumps(body), headers=ICLOUD_HEADERS,
                             timeout=TIMEOUT_SECONDS, allow_redirects=False)
    except requests.RequestException as exc:
        raise AlbumUnreachable(f"Couldn't reach iCloud ({type(exc).__name__}).")
    return resp


def _json(resp):
    try:
        return resp.json()
    except ValueError:
        return None


def _pick_derivative(derivatives: dict):
    """Smallest version that's at least MAX_SIDE on its long side, else the biggest."""
    options = []
    for d in (derivatives or {}).values():
        try:
            w, h = int(d.get("width") or 0), int(d.get("height") or 0)
        except (TypeError, ValueError):
            continue
        if d.get("checksum") and w and h:
            options.append((max(w, h), d["checksum"]))
    if not options:
        return None
    big_enough = [o for o in options if o[0] >= MAX_SIDE]
    return min(big_enough)[1] if big_enough else max(options)[1]


def _icloud_webstream(token: str):
    """-> (base url of the album's server, webstream reply)."""
    base = icloud_base(token)
    resp = _icloud_post(base, "webstream", {"streamCtag": None})
    if resp.status_code == 330:   # album lives on another server
        host = (_json(resp) or {}).get("X-Apple-MMe-Host") or resp.headers.get("X-Apple-MMe-Host")
        if not host or not re.fullmatch(r"[A-Za-z0-9.-]+\.icloud\.com", host):
            raise AlbumError("iCloud sent an unexpected redirect.")
        base = f"https://{host}/{token}/sharedstreams/"
        resp = _icloud_post(base, "webstream", {"streamCtag": None})
    if resp.status_code in (401, 403, 404):
        raise AlbumError("iCloud says this album doesn't exist or isn't public. In Photos, open the "
                         "shared album's settings and check that Public Website is on.")
    if resp.status_code != 200:
        raise _http_error("iCloud", resp.status_code)
    data = _json(resp)
    if not isinstance(data, dict) or not isinstance(data.get("photos"), list):
        raise AlbumError("iCloud sent an unreadable reply.")
    return base, data


def list_icloud(url: str) -> dict:
    shared_id = icloud_shared_id(url)
    if shared_id:
        return list_icloud_shared(shared_id)
    base, data = _icloud_webstream(url.split("#", 1)[1])
    items, videos = [], 0
    for p in data["photos"]:
        if not isinstance(p, dict) or not p.get("photoGuid"):
            continue
        if p.get("mediaAssetType") == "video":
            videos += 1
            continue
        checksum = _pick_derivative(p.get("derivatives"))
        if checksum:
            items.append({"id": p["photoGuid"], "taken_at": _iso(p.get("dateCreated")), "key": checksum})
    return {"title": (data.get("streamName") or "").strip(), "items": items,
            "skipped_videos": videos, "server": base}


def icloud_asset_url(base: str, photo_guid: str, checksum: str):
    """Download link for one photo version. These links expire, so ask just before downloading."""
    r = _icloud_post(base, "webasseturls", {"photoGuids": [photo_guid]})
    if r.status_code != 200:
        return None
    loc = ((_json(r) or {}).get("items") or {}).get(checksum)
    if isinstance(loc, dict) and loc.get("url_location") and loc.get("url_path"):
        return f"https://{loc['url_location']}{loc['url_path']}"
    return None


# --- iCloud shared albums, iOS 27+ (CloudKit) -----------------------------------------
# The album page resolves the link's ID to the album's CloudKit zone, its server and a
# temporary anonymous access token (about 20 minutes), then queries the zone's records.
# Each photo is a CPLAsset (date, edits) pointing to a CPLMaster (the files). Download
# links expire, so a photo's files are looked up again just before downloading.

CK_RESOLVE_URL = ("https://ckdatabasews.icloud.com/database/1/com.apple.photos.cloud/"
                  "production/public/records/resolve")
CK_HEADERS = {"Content-Type": "text/plain", "Origin": "https://photos.icloud.com",
              "Referer": "https://photos.icloud.com/", "User-Agent": BROWSER_UA}
CK_PAGE_SIZE = 200
CK_PHOTO_INDEX = "CPLAssetAndMasterByAssetDateWithoutHiddenOrDeleted"
_CK_PARTITION = re.compile(r"https://p\d+-ckdatabasews\.icloud\.com(:443)?")
# JPEG versions, best first. An edited photo's rendered edit is on the asset record.
# Small photos (about 2048 px or less) have no medium/full versions, and PNGs (e.g.
# screenshots) have only a "large" JPEG; for those the original file is used when it's a
# JPEG or PNG. The original's type is checked first, since a HEIC can't be read here.
_CK_IMAGE_FIELDS = (("asset", "resJPEGMedRes"), ("asset", "resJPEGFullRes"),
                    ("master", "resJPEGMedRes"), ("master", "resJPEGFullRes"),
                    ("master", "resJPEGLargeRes"), ("master", "resOriginalRes"))
_CK_READABLE_ORIGINALS = {"public.jpeg", "public.png"}
_CK_NOT_PUBLIC = ("iCloud says this album doesn't exist or isn't public. In Photos, open the "
                  "shared album's settings and check that the public link is on.")


def icloud_shared_id(url: str):
    """ID from a photos.icloud.com/shared/album/<id> link, else None."""
    parsed = urlparse(url if "://" in url else "https://" + url)
    if (parsed.hostname or "").lower() not in ICLOUD_SHARED_HOSTS:
        return None
    m = _SHARED_ALBUM_PATH.match(parsed.path)
    return m.group(1) if m else None


def _ck_post(url: str, body: dict) -> dict:
    try:
        resp = requests.post(url, data=json.dumps(body), headers=CK_HEADERS, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AlbumUnreachable(f"Couldn't reach iCloud ({type(exc).__name__}).")
    data = _json(resp)
    if resp.status_code in (401, 403, 404):
        raise AlbumError(_CK_NOT_PUBLIC)
    if resp.status_code != 200:
        raise _http_error("iCloud", resp.status_code)
    if not isinstance(data, dict):
        raise AlbumError("iCloud sent an unreadable reply.")
    return data


def _ck_open(shared_id: str) -> dict:
    """Resolve the link -> {url: query endpoint prefix, params, zone, title}.

    The reply also names the album's owner; nothing from it is stored."""
    data = _ck_post(CK_RESOLVE_URL + "?remapEnums=true", {"shortGUIDs": [{"value": shared_id}]})
    results = data.get("results")
    r = results[0] if isinstance(results, list) and results and isinstance(results[0], dict) else {}
    if r.get("serverErrorCode") in ("NOT_FOUND", "ACCESS_DENIED", "AUTHENTICATION_REQUIRED") or r.get("requireAppleLogin"):
        raise AlbumError(_CK_NOT_PUBLIC)
    access, zone = r.get("anonymousPublicAccess") or {}, r.get("zoneID")
    partition = access.get("databasePartition") or ""
    if not (access.get("token") and isinstance(zone, dict) and _CK_PARTITION.fullmatch(partition)):
        raise AlbumError(_CK_NOT_PUBLIC if r.get("serverErrorCode") else "iCloud sent an unreadable reply.")
    title = (((r.get("share") or {}).get("fields") or {}).get("cloudkit.title") or {}).get("value")
    return {
        "url": f"{partition}/database/1/com.apple.photos.cloud/production/shared/records/",
        "params": urlencode({"remapEnums": "true", "sharing_url_key": shared_id,
                             "publicAccessAuthToken": access["token"]}),
        "zone": zone,
        "title": title.strip() if isinstance(title, str) else "",
    }


def _ck_call(ck: dict, endpoint: str, body: dict) -> dict:
    data = _ck_post(f"{ck['url']}{endpoint}?{ck['params']}", {**body, "zoneID": ck["zone"]})
    if not isinstance(data.get("records"), list):
        raise AlbumError("iCloud sent an unreadable reply.")
    return data


def _ck_field(record, name):
    return ((record or {}).get("fields") or {}).get(name, {}).get("value")


def _ck_is_video(master) -> bool:
    item_type = str(_ck_field(master, "itemType") or "").lower()
    return any(word in item_type for word in ("movie", "mpeg", "video", "avi"))


def list_icloud_shared(shared_id: str) -> dict:
    ck = _ck_open(shared_id)
    masters, assets, marker = {}, [], None
    while True:
        body = {"query": {"recordType": CK_PHOTO_INDEX, "filterBy": [{
                    "fieldName": "direction", "comparator": "EQUALS",
                    "fieldValue": {"value": "DESCENDING", "type": "STRING"}}]},   # newest first
                "resultsLimit": CK_PAGE_SIZE}
        if marker:
            body["continuationMarker"] = marker
        data = _ck_call(ck, "query", body)
        for rec in data["records"]:
            if not isinstance(rec, dict) or not rec.get("recordName"):
                continue
            if rec.get("recordType") == "CPLMaster":
                masters[rec["recordName"]] = rec
            elif rec.get("recordType") == "CPLAsset":
                assets.append(rec)
        marker = data.get("continuationMarker")
        if not marker or len(assets) >= MAX_PHOTOS:
            break

    items, videos = [], 0
    for asset in assets:
        master_name = (_ck_field(asset, "masterRef") or {}).get("recordName")
        master = masters.get(master_name)
        if not master:
            continue
        if _ck_is_video(master):
            videos += 1
            continue
        taken = _ck_field(asset, "assetDate") or _ck_field(master, "originalCreationDate")
        items.append({"id": asset["recordName"], "taken_at": _iso(taken), "key": master_name})
    return {"title": ck["title"], "items": items, "skipped_videos": videos, "server": None}


def icloud_shared_image_url(shared_id: str, asset_name: str, master_name: str):
    """Fresh download link for one photo's best JPEG version, or None."""
    ck = _ck_open(shared_id)
    data = _ck_call(ck, "lookup", {"records": [{"recordName": asset_name}, {"recordName": master_name}]})
    records = {"asset": None, "master": None}
    for rec in data["records"]:
        if isinstance(rec, dict):
            if rec.get("recordName") == asset_name:
                records["asset"] = rec
            elif rec.get("recordName") == master_name:
                records["master"] = rec
    for which, field in _CK_IMAGE_FIELDS:
        if field == "resOriginalRes" and _ck_field(records[which], "resOriginalFileType") not in _CK_READABLE_ORIGINALS:
            continue
        url = (_ck_field(records[which], field) or {}).get("downloadURL")
        if isinstance(url, str) and url.startswith("https://"):
            return url.replace("${f}", "photo.jpg")
    return None


# --- Google Photos -----------------------------------------------------------------

_DATA_BLOCK = re.compile(r"AF_initDataCallback\((\{.*?\})\);</script>", re.S)
_DATA_KEY = re.compile(r"[{,]\s*data:\s*")
_OG_TITLE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]*)"', re.I)
_GOOGLE_VIDEO_MARKER = "76647426"   # key Google attaches to video entries


def _google_entries(html: str) -> list:
    """The page embeds the album as JSON in AF_initDataCallback({... data: [...]}) blocks.
    The album's photos are data[1] of the block with the most photo-shaped entries."""
    best = []
    for block in _DATA_BLOCK.findall(html):
        m = _DATA_KEY.search(block)
        if not m:
            continue
        try:
            data, _ = json.JSONDecoder().raw_decode(block, m.end())
        except ValueError:
            continue
        if not (isinstance(data, list) and len(data) > 1 and isinstance(data[1], list)):
            continue
        entries = [e for e in data[1] if _is_google_photo(e)]
        if len(entries) > len(best):
            best = entries
    return best


def _is_google_photo(e) -> bool:
    return (isinstance(e, list) and len(e) >= 3 and isinstance(e[0], str)
            and isinstance(e[1], list) and len(e[1]) >= 3 and isinstance(e[1][0], str)
            and e[1][0].startswith("https://") and "googleusercontent.com/" in e[1][0])


def list_google(url: str) -> dict:
    try:
        resp = requests.get(url, headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"},
                            timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise AlbumUnreachable(f"Couldn't reach Google Photos ({type(exc).__name__}).")
    final_host = (urlparse(resp.url).hostname or "").lower() if resp.url else "photos.google.com"
    if final_host.startswith("accounts.") or resp.status_code in (401, 403):
        raise AlbumError("Google wants a sign-in for this album, so it isn't shared by link. "
                         "In Google Photos, open the album, choose Share → Create link.")
    if resp.status_code == 404:
        raise AlbumError("Google says this album doesn't exist. Check the link, and that link sharing is on.")
    if resp.status_code != 200:
        raise _http_error("Google Photos", resp.status_code)

    items, videos = [], 0
    for e in _google_entries(resp.text):
        if _GOOGLE_VIDEO_MARKER in json.dumps(e):
            videos += 1
            continue
        items.append({"id": e[0], "taken_at": _iso(e[2] if len(e) > 2 else None), "key": e[1][0]})
    if not items and not videos:
        raise AlbumError("Couldn't find any photos on the album page. If the album has photos, "
                         "Google may have changed its page; an iCloud album is more dependable.")
    m = _OG_TITLE.search(resp.text)
    title = m.group(1).split(" - Google Photos")[0].strip() if m else ""
    return {"title": htmllib.unescape(title), "items": items, "skipped_videos": videos, "server": None}


def google_image_url(key: str) -> str:
    # Google resizes on request: "=w1280-h1280" fits inside that box, keeping the shape.
    return f"{key}=w{MAX_SIDE}-h{MAX_SIDE}"


# --- Shared helpers ----------------------------------------------------------------

def _iso(value):
    """iCloud gives ISO strings, Google gives epoch milliseconds. Returns naive UTC ISO or None."""
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        elif isinstance(value, str) and value:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            return None
    except (ValueError, OverflowError, OSError):
        return None
    if dt.tzinfo:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="seconds")


def list_album(provider: str, url: str) -> dict:
    """{title, items: [{id, taken_at, key}], skipped_videos, server}."""
    if provider == "icloud":
        return list_icloud(url)
    if provider == "google":
        return list_google(url)
    raise AlbumError(f"Unknown album type {provider!r}.")


def download_image(url: str, dest: Path) -> tuple[int, int]:
    """Download, fix rotation, shrink to fit MAX_SIDE, save as JPEG. Returns (width, height)."""
    try:
        with requests.get(url, headers={"User-Agent": BROWSER_UA}, timeout=TIMEOUT_SECONDS, stream=True) as resp:
            if resp.status_code != 200:
                raise _http_error("Download", resp.status_code, "failed")
            buf = io.BytesIO()
            for chunk in resp.iter_content(64 * 1024):
                buf.write(chunk)
                if buf.tell() > MAX_DOWNLOAD_BYTES:
                    raise AlbumError("Photo is too large.")
    except requests.RequestException as exc:
        raise AlbumUnreachable(f"Download failed ({type(exc).__name__}).")
    try:
        with Image.open(io.BytesIO(buf.getvalue())) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(".tmp")
            img.save(tmp, "JPEG", quality=85, optimize=True)
            tmp.replace(dest)
            return img.size
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise AlbumError(f"Not a readable image ({exc.__class__.__name__}).")


# --- Storage -----------------------------------------------------------------------

def photo_root(data_dir) -> Path:
    return Path(data_dir) / "photos"


_ALBUM_COLUMNS = ("SELECT a.*, "
                  "(SELECT COUNT(*) FROM photos p WHERE p.album_id = a.id) AS photo_count, "
                  "(SELECT COUNT(*) FROM photos p WHERE p.album_id = a.id AND p.filename IS NOT NULL) AS cached_count "
                  "FROM photo_albums a ")


def list_albums(conn):
    return conn.execute(_ALBUM_COLUMNS + "ORDER BY a.name COLLATE NOCASE").fetchall()


def get_album(conn, album_id):
    return conn.execute(_ALBUM_COLUMNS + "WHERE a.id = ?", (album_id,)).fetchone()


def create_album(conn, name, url, provider) -> int:
    with conn:
        return conn.execute("INSERT INTO photo_albums (name, url, provider) VALUES (?, ?, ?)",
                            (name, url, provider)).lastrowid


def update_album(conn, album_id, name, url, provider, enabled, root):
    old = get_album(conn, album_id)
    changed = old is not None and old["url"] != url
    with conn:
        conn.execute("UPDATE photo_albums SET name = ?, url = ?, provider = ?, enabled = ? WHERE id = ?",
                     (name, url, provider, int(bool(enabled)), album_id))
        if changed:   # a different album: its photos go
            conn.execute("DELETE FROM photos WHERE album_id = ?", (album_id,))
            conn.execute("UPDATE photo_albums SET last_fetched = NULL, last_error = NULL, remote_count = 0, "
                         "skipped_videos = 0, server = NULL WHERE id = ?", (album_id,))
    if changed:
        shutil.rmtree(Path(root) / str(album_id), ignore_errors=True)


def delete_album(conn, album_id, root):
    with conn:
        conn.execute("DELETE FROM photo_albums WHERE id = ?", (album_id,))
    shutil.rmtree(Path(root) / str(album_id), ignore_errors=True)


def get_interval_minutes(conn) -> int:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (INTERVAL_KEY,)).fetchone()
    try:
        return min(MAX_INTERVAL_MINUTES, max(MIN_INTERVAL_MINUTES, int(row[0])))
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_MINUTES


def set_interval_minutes(conn, minutes: int):
    if not MIN_INTERVAL_MINUTES <= minutes <= MAX_INTERVAL_MINUTES:
        raise ValueError(f"Choose between {MIN_INTERVAL_MINUTES} and {MAX_INTERVAL_MINUTES} minutes.")
    with conn:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (INTERVAL_KEY, str(minutes)))


def for_display(conn) -> list:
    """Every photo in shown albums: [{id, cached}]. The display falls back to cached
    photos when a download fails (no internet)."""
    return [{"id": r["id"], "cached": r["filename"] is not None} for r in conn.execute(
        "SELECT p.id, p.filename FROM photos p JOIN photo_albums a ON a.id = p.album_id "
        "WHERE a.enabled = 1 ORDER BY p.id")]


# --- Fetching on demand ---------------------------------------------------------------

_fetch_lock = threading.Lock()   # one download at a time; the display asks for one photo per interval


def _filename(remote_id: str) -> str:
    return hashlib.sha1(remote_id.encode()).hexdigest()[:20] + ".jpg"


def _source_url(conn, album, photo):
    if album["provider"] == "google":
        return google_image_url(photo["key"])
    shared_id = icloud_shared_id(album["url"])
    if shared_id:
        url = icloud_shared_image_url(shared_id, photo["remote_id"], photo["key"])
        if url is None:
            raise AlbumError("iCloud didn't give a download link for this photo.")
        return url
    token = album["url"].split("#", 1)[1]
    base = album["server"]
    url = icloud_asset_url(base, photo["remote_id"], photo["key"]) if base else None
    if url is None:   # server unknown or moved: ask iCloud again, once
        base, _ = _icloud_webstream(token)
        with conn:
            conn.execute("UPDATE photo_albums SET server = ? WHERE id = ?", (base, album["id"]))
        url = icloud_asset_url(base, photo["remote_id"], photo["key"])
    if url is None:
        raise AlbumError("iCloud didn't give a download link for this photo.")
    return url


def _cached_path(conn, photo_id, root):
    photo = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
    if photo is None or not photo["filename"]:
        return photo, None
    path = Path(root) / str(photo["album_id"]) / photo["filename"]
    return photo, path if path.is_file() else None


def get_photo(conn, photo_id, root):
    """Path to the photo's cached file, downloading it first if needed. None if unknown.
    Raises AlbumUnreachable if the album's service can't be reached (e.g. no internet), or
    AlbumError if this photo can't be fetched (no download link, unreadable file)."""
    root = Path(root)
    photo, path = _cached_path(conn, photo_id, root)
    if photo is None:
        return None
    if path is None:
        with _fetch_lock:   # cached photos are served without waiting on a slow download
            photo, path = _cached_path(conn, photo_id, root)   # another request may have fetched it
            if photo is None:
                return None
            if path is None:
                name = _filename(photo["remote_id"])
                path = root / str(photo["album_id"]) / name
                album = get_album(conn, photo["album_id"])
                width, height = download_image(_source_url(conn, album, photo), path)
                with conn:
                    conn.execute("UPDATE photos SET filename = ?, width = ?, height = ? WHERE id = ?",
                                 (name, width, height, photo_id))
    with conn:
        conn.execute("UPDATE photos SET last_used = ? WHERE id = ?",
                     (datetime.now().isoformat(timespec="seconds"), photo_id))
    prune_cache(conn, root)
    return path


def prune_cache(conn, root, keep=None):
    """Delete all but the `keep` most recently shown cached photos."""
    keep = CACHE_SIZE if keep is None else keep
    old = conn.execute("SELECT id, album_id, filename FROM photos WHERE filename IS NOT NULL "
                       "ORDER BY last_used DESC, id DESC LIMIT -1 OFFSET ?", (keep,)).fetchall()
    for row in old:
        (Path(root) / str(row["album_id"]) / row["filename"]).unlink(missing_ok=True)
        with conn:
            conn.execute("UPDATE photos SET filename = NULL WHERE id = ?", (row["id"],))
    return len(old)


# --- Sync (album lists only) ------------------------------------------------------------

def sync_album(conn, album_id, root) -> dict:
    """Bring the stored photo list in line with the album. Downloads nothing.
    Returns {added, removed, error}. Never raises AlbumError."""
    result = {"added": 0, "removed": 0, "error": None}
    album = get_album(conn, album_id)
    if album is None:
        return result
    try:
        listing = list_album(album["provider"], album["url"])
    except AlbumError as exc:
        with conn:
            conn.execute("UPDATE photo_albums SET last_error = ? WHERE id = ?", (str(exc), album_id))
        log.warning("Photo album %s: %s", album["name"], exc)
        result["error"] = str(exc)
        return result

    items = sorted(listing["items"], key=lambda it: it["taken_at"] or "", reverse=True)[:MAX_PHOTOS]
    wanted = {it["id"]: it for it in items}
    have = {r["remote_id"]: r for r in conn.execute(
        "SELECT id, remote_id, filename FROM photos WHERE album_id = ?", (album_id,))}
    album_dir = Path(root) / str(album_id)
    with conn:
        for remote_id, row in have.items():
            if remote_id not in wanted:
                conn.execute("DELETE FROM photos WHERE id = ?", (row["id"],))
                if row["filename"]:
                    (album_dir / row["filename"]).unlink(missing_ok=True)
                result["removed"] += 1
        for it in items:
            if it["id"] in have:
                conn.execute("UPDATE photos SET key = ?, taken_at = ? WHERE id = ?",
                             (it["key"], it["taken_at"], have[it["id"]]["id"]))
            else:
                conn.execute("INSERT INTO photos (album_id, remote_id, key, taken_at) VALUES (?, ?, ?, ?)",
                             (album_id, it["id"], it["key"], it["taken_at"]))
                result["added"] += 1
        conn.execute("UPDATE photo_albums SET last_fetched = ?, last_error = NULL, remote_count = ?, "
                     "skipped_videos = ?, server = COALESCE(?, server) WHERE id = ?",
                     (datetime.now().isoformat(timespec="seconds"), len(items),
                      listing["skipped_videos"], listing["server"], album_id))
    return result


def sync_all(conn, root) -> dict:
    """Sync every shown album. Returns {album_id: result}."""
    ids = [r["id"] for r in conn.execute("SELECT id FROM photo_albums WHERE enabled = 1")]
    return {album_id: sync_album(conn, album_id, root) for album_id in ids}
