import base64
import json
import logging
import os
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API_URL = "https://api.spotify.com/v1"
CALLBACK_PATH = "/api/spotify/callback"
SCOPES = (
    "user-read-playback-state user-read-currently-playing user-modify-playback-state "
    "playlist-read-private playlist-read-collaborative"
)
DEVICE_NAME = "Home Board"
TOKEN_NAME = "spotify.json"
TIMEOUT_S = 5
TOKEN_MARGIN_S = 60
NOW_EVERY_S = 3
SETTLE_S = (0.5, 1.5, 3, 6)
STATE_TTL_S = 600
LIMIT_S = 30
LIMIT_MAX_S = 600
HELPER_URL = "http://127.0.0.1:8002"
NO_SPEAKER = "Could not reach the Home Board speaker. Try again."
DEVICE_WAIT_S = 3
DEVICE_POLL_S = 1
DEVICE_EVERY_S = 10
RESTART_WAIT_S = 20
RESTART_EVERY_S = 300
RESTART_TIMEOUT_S = 20
REPEAT_MODES = {"off": "off", "context": "all", "track": "one"}
QUEUE_SCOPE = "user-read-currently-playing"

log = logging.getLogger(__name__)
_lock = threading.Lock()
_now_lock = threading.Lock()
_token: dict = {}
_now: dict = {}
_active: dict = {}
_profile: dict = {}
_settle: dict = {"job": None, "worker": None}
_settle_cv = threading.Condition()
_states: dict[str, float] = {}
_limit: dict = {}
_device: dict = {}
_restart: dict = {}
_restart_lock = threading.Lock()


class NotLinked(Exception):
    pass


class SpotifyError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


_tls = None


def _context() -> ssl.SSLContext:
    global _tls
    if _tls is None:
        _tls = ssl.create_default_context()
    return _tls


def fetch(method: str, url: str, headers=None, body: bytes | None = None):
    req = urllib.request.Request(
        url, data=body, method=method, headers={"User-Agent": "homeboard", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S, context=_context()) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
        if status == 429:
            _limit["after"] = _retry_after(e.headers)
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def _retry_after(headers) -> float:
    try:
        value = float((headers or {}).get("Retry-After") or LIMIT_S)
    except (TypeError, ValueError):
        value = LIMIT_S
    return min(max(value, 1.0), LIMIT_MAX_S)


def _clock() -> float:
    return time.monotonic()


def limited_for() -> float:
    return max(0.0, _limit.get("until", 0.0) - _clock())


def credentials() -> tuple[str, str] | None:
    values = {}
    creds = os.environ.get("CREDENTIALS_DIRECTORY")
    if creds:
        try:
            text = (Path(creds) / "spotify").read_text(encoding="utf-8")
        except OSError:
            text = ""
        for line in text.splitlines():
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    cid = values.get("SPOTIFY_CLIENT_ID") or os.environ.get("SPOTIFY_CLIENT_ID")
    secret = values.get("SPOTIFY_CLIENT_SECRET") or os.environ.get("SPOTIFY_CLIENT_SECRET")
    return (cid, secret) if cid and secret else None


def _creds() -> tuple[str, str]:
    creds = credentials()
    if creds is None:
        raise NotLinked("no credentials")
    return creds


def token_path(data_dir) -> Path:
    return Path(data_dir) / TOKEN_NAME


def _refresh_token(data_dir) -> str | None:
    try:
        return json.loads(token_path(data_dir).read_text(encoding="utf-8")).get("refresh_token")
    except (OSError, ValueError, AttributeError):
        return None


def _save_refresh_token(data_dir, refresh: str) -> None:
    path = token_path(data_dir)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"refresh_token": refresh}), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def forget(data_dir=None) -> None:
    with _lock:
        if data_dir is not None:
            token_path(data_dir).unlink(missing_ok=True)
        _token.clear()
        _profile.clear()
        _limit.clear()
        _device.clear()
        _restart.clear()
    with _now_lock:
        _now.clear()
        _active.clear()


def clear_now() -> None:
    with _now_lock:
        _now.clear()


def on_board() -> bool:
    return _active.get("on_board") is True


def local_done(volume=None) -> None:
    threading.Thread(target=_local_done, args=(volume,), name="spotify-local", daemon=True).start()


def _local_done(volume) -> None:
    with _now_lock:
        data = _now.get("data")
        if volume is None or data is None:
            _now.clear()
        else:
            _now["data"] = {**data, "volume": volume}


def linked(data_dir) -> dict:
    if credentials() is None:
        return {"linked": False, "reason": "no credentials"}
    if _refresh_token(data_dir) is None:
        return {"linked": False, "reason": "not linked"}
    return {"linked": True}


def authorize_url(redirect_uri: str) -> str:
    cid, _ = _creds()
    state = secrets.token_urlsafe(24)
    now = _clock()
    with _lock:
        for s, expires in list(_states.items()):
            if expires < now:
                del _states[s]
        _states[state] = now + STATE_TTL_S
    query = {
        "client_id": cid,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": SCOPES,
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def check_state(state: str | None) -> bool:
    with _lock:
        expires = _states.pop(state, None) if state else None
    return expires is not None and expires >= _clock()


def _token_call(form: dict) -> dict:
    cid, secret = _creds()
    basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    status, data = fetch(
        "POST",
        TOKEN_URL,
        {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        urlencode(form).encode(),
    )
    if status == 400:
        raise NotLinked("sign in again")
    if status >= 400 or not isinstance(data, dict) or "access_token" not in data:
        raise SpotifyError(502, "spotify token error")
    return data


def _keep_token(data: dict) -> str:
    _token["access"] = data["access_token"]
    _token["expires"] = _clock() + int(data.get("expires_in", 3600))
    _token["scope"] = data.get("scope")
    return _token["access"]


def exchange_code(data_dir, code: str, redirect_uri: str) -> None:
    data = _token_call(
        {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri}
    )
    if not data.get("refresh_token"):
        raise SpotifyError(502, "spotify gave no refresh token")
    with _lock:
        _save_refresh_token(data_dir, data["refresh_token"])
        _keep_token(data)
        _profile.clear()
    with _now_lock:
        _now.clear()


def access_token(data_dir) -> str:
    _creds()
    with _lock:
        if _token.get("access") and _token["expires"] - TOKEN_MARGIN_S > _clock():
            return _token["access"]
        refresh = _refresh_token(data_dir)
        if refresh is None:
            raise NotLinked("not linked")
        data = _token_call({"grant_type": "refresh_token", "refresh_token": refresh})
        if data.get("refresh_token") and data["refresh_token"] != refresh:
            _save_refresh_token(data_dir, data["refresh_token"])
        return _keep_token(data)


def api(data_dir, method: str, path: str, payload=None, query=None):
    url = path if path.startswith("https://") else API_URL + path
    if query:
        url += "?" + urlencode(query)
    body = json.dumps(payload).encode() if payload is not None else None
    if body is None and method != "GET":
        body = b""
    wait = limited_for()
    if wait > 0:
        raise SpotifyError(429, f"spotify rate limited, retry in {int(wait) + 1} s")
    for attempt in (1, 2):
        headers = {"Authorization": f"Bearer {access_token(data_dir)}"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        status, data = fetch(method, url, headers, body)
        if status == 401 and attempt == 1:
            with _lock:
                _token.clear()
            continue
        break
    if status == 429:
        wait = _limit.pop("after", LIMIT_S)
        _limit["until"] = max(_limit.get("until", 0.0), _clock() + wait)
        raise SpotifyError(429, f"spotify rate limited, retry in {int(wait)} s")
    if status == 404 and path.startswith("/me/player"):
        raise SpotifyError(409, "no active device")
    if status >= 400:
        message = data.get("error") if isinstance(data, dict) else None
        if isinstance(message, dict):
            message = message.get("message")
        player = path.startswith("/me/player") and status == 403
        raise SpotifyError(409 if player else 502, str(message or f"spotify error {status}"))
    return data


def _find(data_dir) -> dict | None:
    devices = (api(data_dir, "GET", "/me/player/devices") or {}).get("devices") or []
    board = next((d for d in devices if d.get("name") == DEVICE_NAME), None)
    with _lock:
        _device["at"] = _clock()
        _device["state"] = {
            "found": board is not None,
            "active": bool(board and board.get("is_active")),
        }
    return board


def _wait_for(data_dir, until: float) -> dict | None:
    while True:
        board = _find(data_dir)
        if board is not None or _clock() >= until:
            return board
        time.sleep(max(0.0, min(DEVICE_POLL_S, until - _clock())))


def restart_speaker() -> bool:
    req = urllib.request.Request(
        HELPER_URL + "/soloist/restart",
        data=b"{}",
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=RESTART_TIMEOUT_S) as resp:
            return resp.status == 200
    except (OSError, ValueError):
        return False


def _after_restart(data_dir) -> dict | None:
    with _restart_lock:
        at = _restart.get("at")
        if at is None or _clock() - at >= RESTART_EVERY_S:
            log.warning("Home Board speaker missing from Spotify devices, restarting Soloist")
            _restart["at"] = at = _clock()
            if not restart_speaker():
                log.warning("Soloist restart failed")
                return None
    if _clock() >= at + RESTART_WAIT_S:
        return None
    return _wait_for(data_dir, at + RESTART_WAIT_S)


def _board(data_dir) -> dict:
    board = _wait_for(data_dir, _clock() + DEVICE_WAIT_S)
    if board is None:
        board = _after_restart(data_dir)
    if board is None:
        raise SpotifyError(409, NO_SPEAKER)
    return board


def device(data_dir) -> dict:
    with _lock:
        if _device.get("state") and _clock() - _device["at"] < DEVICE_EVERY_S:
            return dict(_device["state"])
    _find(data_dir)
    with _lock:
        return dict(_device["state"])


def _take_over(data_dir, play: bool) -> str:
    board = _board(data_dir)
    api(data_dir, "PUT", "/me/player", {"device_ids": [board["id"]], "play": play})
    return board["id"]


def control(data_dir, method: str, path: str, payload=None, query=None) -> dict:
    try:
        try:
            api(data_dir, method, path, payload, query)
        except SpotifyError as e:
            if e.detail != "no active device":
                raise
            play = path == "/me/player/play"
            device = _take_over(data_dir, play)
            try:
                api(data_dir, method, path, payload, {**(query or {}), "device_id": device})
            except SpotifyError as retry:
                redundant = path == "/me/player/pause" or (play and payload is None)
                if not (redundant and retry.status == 409):
                    raise
    finally:
        with _now_lock:
            _now.clear()
    return {"linked": True, "ok": True}


def play_here(data_dir) -> dict:
    try:
        board = _board(data_dir)
        api(data_dir, "PUT", "/me/player", {"device_ids": [board["id"]], "play": True})
    finally:
        with _now_lock:
            _now.clear()
    return {"linked": True, "ok": True}


def _largest(images) -> str | None:
    images = [i for i in images or [] if i.get("url")]
    if not images:
        return None
    return max(images, key=lambda i: (i.get("width") or 0) * (i.get("height") or 0))["url"]


def _empty(stale=False) -> dict:
    return {
        "linked": True,
        "playing": False,
        "on_board": False,
        "track": None,
        "artist": None,
        "album": None,
        "cover": None,
        "progress_ms": None,
        "duration_ms": None,
        "volume": None,
        "device": None,
        "shuffle": None,
        "repeat": None,
        "playlist": None,
        "stale": stale,
    }


def _playlist(context) -> dict | None:
    if not isinstance(context, dict) or context.get("type") != "playlist":
        return None
    uri = context.get("uri") or ""
    if not uri.startswith("spotify:playlist:") or not uri.removeprefix("spotify:playlist:"):
        return None
    return {"id": uri.removeprefix("spotify:playlist:"), "name": None}


def _shape(data) -> dict:
    if not isinstance(data, dict) or not data.get("item"):
        return _empty()
    item = data["item"]
    album = item.get("album") or {}
    device = data.get("device") or {}
    return {
        "linked": True,
        "playing": bool(data.get("is_playing")),
        "on_board": device.get("name") == DEVICE_NAME,
        "track": item.get("name"),
        "artist": ", ".join(a["name"] for a in item.get("artists") or [] if a.get("name")) or None,
        "album": album.get("name"),
        "cover": _largest(album.get("images")),
        "progress_ms": data.get("progress_ms"),
        "duration_ms": item.get("duration_ms"),
        "volume": device.get("volume_percent"),
        "device": device.get("name"),
        "shuffle": bool(data.get("shuffle_state")),
        "repeat": REPEAT_MODES.get(data.get("repeat_state"), "off"),
        "playlist": _playlist(data.get("context")),
        "stale": False,
    }


def now_playing(data_dir, fresh=False) -> dict:
    with _now_lock:
        if not fresh and _now.get("data") is not None and _clock() - _now["at"] < NOW_EVERY_S:
            return _now["data"]
        _now["at"] = _clock()
        try:
            _now["data"] = _shape(api(data_dir, "GET", "/me/player"))
            _now["ok"] = time.time()
            _active["on_board"] = _now["data"]["on_board"]
        except (OSError, SpotifyError) as e:
            log.warning("spotify now playing failed: %s", e)
            last = _now.get("data") or _empty()
            _now["data"] = {
                **last,
                "stale": True,
                "reason": _reason(e),
                "retry_s": int(limited_for()) + 1 if limited_for() else None,
                "updated": _now.get("ok"),
            }
        return _now["data"]


def _reason(error) -> str:
    if isinstance(error, SpotifyError) and error.status == 429:
        return "rate limited"
    if isinstance(error, SpotifyError):
        return "spotify error"
    return "unreachable"


def _seen(now) -> tuple:
    now = now or {}
    return (*tuple(
        now.get(k)
        for k in (
            "track",
            "artist",
            "album",
            "cover",
            "duration_ms",
            "playing",
            "device",
            "shuffle",
            "repeat",
        )
    ), (now.get("playlist") or {}).get("id"))


def seen_now() -> tuple:
    return _seen(_now.get("data"))


def settle(data_dir, publish, last=None) -> None:
    delays = tuple(SETTLE_S)
    if last is None:
        with _now_lock:
            last = _seen(_now.get("data"))
    with _settle_cv:
        start = time.monotonic()
        _settle["job"] = (
            {
                "data_dir": data_dir,
                "publish": publish,
                "last": last,
                "due": [start + at for at in delays],
            }
            if delays
            else None
        )
        if _settle["job"] is not None and _settle.get("worker") is None:
            _settle["worker"] = threading.Thread(
                target=_settle_loop, name="spotify-settle", daemon=True
            )
            _settle["worker"].start()
        _settle_cv.notify_all()


def _settle_loop() -> None:
    while True:
        with _settle_cv:
            while True:
                job = _settle.get("job")
                if job is None:
                    _settle["worker"] = None
                    return
                wait = job["due"][0] - time.monotonic()
                if wait <= 0:
                    break
                _settle_cv.wait(wait)
            job["due"].pop(0)
            if not job["due"]:
                _settle["job"] = None
        if not _settle_check(job):
            with _settle_cv:
                if _settle.get("job") is job:
                    _settle["job"] = None


def _settle_check(job) -> bool:
    try:
        now = now_playing(job["data_dir"], True)
    except NotLinked:
        return False
    if now.get("stale"):
        return True
    seen = _seen(now)
    if seen != job["last"]:
        job["last"] = seen
        job["publish"]("spotify_changed")
    return True


def _queue_item(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    artists = item.get("artists") or []
    cover = _largest((item.get("album") or {}).get("images"))
    if cover is None:
        cover = _largest(item.get("images")) or _largest((item.get("show") or {}).get("images"))
    return {
        "uri": item.get("uri"),
        "title": item.get("name"),
        "artist": ", ".join(a["name"] for a in artists if a and a.get("name")) or None,
        "cover": cover,
        "duration_ms": item.get("duration_ms"),
    }


def queue(data_dir) -> dict:
    access_token(data_dir)
    scope = _token.get("scope")
    if isinstance(scope, str) and QUEUE_SCOPE not in scope.split():
        return {"linked": True, "needs_signin": True, "songs": []}
    data = api(data_dir, "GET", "/me/player/queue") or {}
    now = _queue_item(data.get("currently_playing"))
    if now is not None:
        now.pop("duration_ms")
    songs = [s for s in map(_queue_item, data.get("queue") or []) if s is not None]
    return {"linked": True, "now": now, "songs": songs}


def profile(data_dir) -> dict:
    with _lock:
        if "display_name" in _profile:
            return {"linked": True, "display_name": _profile["display_name"]}
    data = api(data_dir, "GET", "/me") or {}
    name = data.get("display_name") or data.get("id") or None
    with _lock:
        _profile["display_name"] = name
    return {"linked": True, "display_name": name}


def playlists(data_dir) -> list[dict]:
    out = []
    url = "/me/playlists"
    query = {"limit": 50}
    while url:
        data = api(data_dir, "GET", url, query=query) or {}
        for p in data.get("items") or []:
            if not p or not p.get("id"):
                continue
            tracks = p.get("tracks") or p.get("items") or {}
            out.append(
                {
                    "id": p["id"],
                    "name": p.get("name"),
                    "cover": _largest(p.get("images")),
                    "tracks": tracks.get("total") if isinstance(tracks, dict) else None,
                }
            )
        url, query = data.get("next"), None
    return out


def play_playlist(data_dir, playlist_id: str) -> dict:
    board = _board(data_dir)
    if not board.get("is_active"):
        api(data_dir, "PUT", "/me/player", {"device_ids": [board["id"]], "play": False})
    return control(
        data_dir,
        "PUT",
        "/me/player/play",
        {"context_uri": f"spotify:playlist:{playlist_id}"},
        {"device_id": board["id"]},
    )
