import logging
import os
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app import db, events, routes_sound, spotify
from app.auth import is_tunnel
from app.routes_photos import Conn

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/spotify")

LOCAL_TIMEOUT_S = 3


class Volume(BaseModel):
    percent: int = Field(ge=0, le=100)


class Shuffle(BaseModel):
    on: bool


class Repeat(BaseModel):
    mode: Literal["off", "all", "one"]


class Seek(BaseModel):
    ms: int = Field(ge=0)


REPEAT_STATES = {"off": "off", "all": "context", "one": "track"}


class PlaylistId(BaseModel):
    id: str = Field(min_length=1)


class PlayerEvent(BaseModel):
    type: str | None = None
    status: str | None = None


class QueueMove(BaseModel):
    uri: str = Field(min_length=1)
    start: int = Field(ge=0, alias="from")
    to: int = Field(ge=0)


class QueueSong(BaseModel):
    uri: str = Field(min_length=1)
    index: int = Field(ge=0)


class ShownPlaylist(BaseModel):
    id: str = Field(min_length=1)
    name: str | None = None
    cover: str | None = None


def redirect_uri(request: Request) -> str:
    host = os.environ.get("HOMEBOARD_HOST")
    if host:
        return f"https://{host}{spotify.CALLBACK_PATH}"
    return str(request.base_url).rstrip("/") + spotify.CALLBACK_PATH


def _data_dir(request: Request):
    return request.app.state.data_dir


def _call(fn, *args):
    try:
        return fn(*args)
    except spotify.NotLinked as e:
        return {"linked": False, "reason": str(e)}
    except spotify.SpotifyError as e:
        if e.status != 409:
            log.warning(
                "spotify %s failed: %s %s (spotify %s)",
                getattr(fn, "__name__", fn),
                e.status,
                e.detail,
                e.spotify,
            )
        return JSONResponse({"detail": e.detail}, status_code=e.status)
    except OSError as e:
        log.warning("spotify %s unreachable: %r", getattr(fn, "__name__", fn), e)
        return JSONResponse({"detail": "spotify unreachable"}, status_code=503)


def _local(command: str, value: int | str | None = None) -> bool:
    if not spotify.on_board():
        return False
    body = {"command": command} if value is None else {"command": command, "value": value}
    return routes_sound.helper("POST", "/soloist", LOCAL_TIMEOUT_S, body).status_code == 200


def _command(request: Request, fn, *args, local: str | None = None, value=None):
    data_dir = _data_dir(request)
    before = spotify.seen_now()
    try:
        if local and _local(local, value):
            spotify.local_done()
            return {"linked": True, "ok": True}
        return _call(fn, data_dir, *args)
    finally:
        spotify.settle(data_dir, events.publish, before)


def _queue_change(request: Request, fn, *args):
    out = _call(fn, _data_dir(request), *args)
    if isinstance(out, dict) and out.get("edited"):
        events.publish("spotify_changed")
    return out


@router.get("/login")
def login(request: Request):
    try:
        url = spotify.authorize_url(redirect_uri(request))
    except spotify.NotLinked as e:
        return {"linked": False, "reason": str(e)}
    return RedirectResponse(url, status_code=303)


@router.get("/callback")
def callback(request: Request, state: str | None = None, code: str | None = None):
    if not spotify.check_state(state):
        return JSONResponse({"detail": "bad state"}, status_code=400)
    if not code:
        return RedirectResponse("/admin/settings", status_code=303)
    out = _call(spotify.exchange_code, _data_dir(request), code, redirect_uri(request))
    if out is not None:
        return out
    return RedirectResponse("/admin/settings", status_code=303)


@router.post("/unlink")
def unlink(request: Request):
    spotify.forget(_data_dir(request))
    return spotify.linked(_data_dir(request))


@router.get("/now")
def now(request: Request, conn: Conn, fresh: bool = False):
    out = _call(spotify.now_playing, _data_dir(request), *((True,) if fresh else ()))
    playlist = out.get("playlist") if isinstance(out, dict) else None
    if not playlist or playlist.get("name") is not None:
        return out
    names = {r["id"]: r["name"] for r in db.list_spotify_playlists(conn)}
    return {**out, "playlist": {**playlist, "name": names.get(playlist["id"])}}


@router.get("/queue")
def queue(request: Request):
    return _call(spotify.queue, _data_dir(request))


@router.post("/queue/move")
def queue_move(body: QueueMove, request: Request):
    return _queue_change(request, spotify.move, body.uri, body.start, body.to)


@router.post("/queue/remove")
def queue_remove(body: QueueSong, request: Request):
    return _queue_change(request, spotify.remove, body.uri, body.index)


@router.post("/queue/undo")
def queue_undo(request: Request):
    return _queue_change(request, spotify.undo)


@router.post("/queue/jump")
def queue_jump(body: QueueSong, request: Request):
    before = spotify.seen_now()
    try:
        return _queue_change(request, spotify.jump, body.uri, body.index)
    finally:
        spotify.settle(_data_dir(request), events.publish, before)


@router.get("/device")
def speaker_device(request: Request):
    return _call(spotify.device, _data_dir(request))


@router.get("/me")
def me(request: Request):
    return _call(spotify.profile, _data_dir(request))


@router.post("/event")
def player_event(body: PlayerEvent, request: Request):
    host = request.client.host if request.client else None
    if is_tunnel(request.scope) or host not in events.LOCAL_HOSTS:
        return JSONResponse({"detail": "local only"}, status_code=403)
    spotify.settle(_data_dir(request), events.publish)
    spotify.clear_now()
    events.publish("spotify_changed")
    return {"ok": True}


@router.post("/play")
def play(request: Request):
    return _command(request, spotify.control, "PUT", "/me/player/play", local="play")


@router.post("/play-here")
def play_here(request: Request):
    return _command(request, spotify.play_here)


@router.post("/pause")
def pause(request: Request):
    return _command(request, spotify.control, "PUT", "/me/player/pause", local="pause")


@router.post("/next")
def next_track(request: Request):
    if spotify.order_next():
        return _command(request, spotify.next_in_order)
    return _command(request, spotify.control, "POST", "/me/player/next", local="next")


@router.post("/previous")
def previous_track(request: Request):
    return _command(request, spotify.control, "POST", "/me/player/previous", local="prev")


@router.put("/volume")
def volume(body: Volume, request: Request):
    if _local("volume", body.percent):
        spotify.local_done(body.percent)
        return {"linked": True, "ok": True}
    return _call(
        spotify.control,
        _data_dir(request),
        "PUT",
        "/me/player/volume",
        None,
        {"volume_percent": body.percent},
    )


@router.put("/shuffle")
def shuffle(body: Shuffle, request: Request):
    state = "true" if body.on else "false"
    spotify.drop_order()
    return _command(
        request,
        spotify.control,
        "PUT",
        "/me/player/shuffle",
        None,
        {"state": state},
        local="shuffle",
        value="on" if body.on else "off",
    )


@router.put("/repeat")
def repeat(body: Repeat, request: Request):
    state = REPEAT_STATES[body.mode]
    return _command(
        request,
        spotify.control,
        "PUT",
        "/me/player/repeat",
        None,
        {"state": state},
        local="repeat",
        value=state,
    )


@router.put("/seek")
def seek(body: Seek, request: Request):
    return _command(
        request,
        spotify.control,
        "PUT",
        "/me/player/seek",
        None,
        {"position_ms": body.ms},
        local="seek",
        value=body.ms,
    )


@router.get("/playlists")
def playlists(request: Request):
    out = _call(spotify.playlists, _data_dir(request))
    return {"linked": True, "playlists": out} if isinstance(out, list) else out


@router.post("/play-playlist")
def play_playlist(body: PlaylistId, request: Request):
    return _command(request, spotify.play_playlist, body.id)


@router.get("/shown")
def shown(conn: Conn):
    return [dict(r) for r in db.list_spotify_playlists(conn)]


@router.put("/shown")
def set_shown(body: list[ShownPlaylist], conn: Conn):
    rows = db.set_spotify_playlists(conn, [p.model_dump() for p in body])
    return [dict(r) for r in rows]
