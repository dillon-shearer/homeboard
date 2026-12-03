import time

import pytest
from fastapi.responses import JSONResponse

from app import routes_sound, spotify
from tests.test_sound import free_port
from tests.test_spotify import PLAYER, client, creds, data_dir, fake, linked

__all__ = ["client", "creds", "data_dir", "fake", "linked"]

SETTLE = spotify.settle
OTHER = {**PLAYER, "device": {"id": "ph", "name": "Phone", "is_active": True, "volume_percent": 40}}


@pytest.fixture
def helper(monkeypatch):
    sent = []

    def fake_helper(method, path, timeout=None, body=None):
        sent.append((method, path, body))
        return JSONResponse({"status": 0})

    monkeypatch.setattr(routes_sound, "helper", fake_helper)
    monkeypatch.setattr(spotify, "settle", lambda *a, **k: None)
    return sent


def _player_calls(fake):
    return [(m, p) for m, p in fake.paths() if p.startswith("/me/player") and m != "GET"]


def test_next_on_the_board_goes_to_soloist_not_the_web_api(linked, fake, helper):
    assert linked.get("/api/spotify/now").json()["on_board"] is True
    r = linked.post("/api/spotify/next")
    assert r.status_code == 200 and r.json() == {"linked": True, "ok": True}
    r = linked.put("/api/spotify/volume", json={"percent": 62})
    assert r.status_code == 200
    assert helper == [
        ("POST", "/soloist", {"command": "next"}),
        ("POST", "/soloist", {"command": "volume", "value": 62}),
    ]
    assert _player_calls(fake) == []


def test_helper_down_falls_back_to_the_web_api(linked, fake, monkeypatch):
    monkeypatch.setattr(routes_sound, "HELPER_URL", f"http://127.0.0.1:{free_port()}")
    monkeypatch.setattr(spotify, "settle", lambda *a, **k: None)
    linked.get("/api/spotify/now")
    r = linked.post("/api/spotify/next")
    assert r.status_code == 200 and r.json() == {"linked": True, "ok": True}
    assert _player_calls(fake) == [("POST", "/me/player/next")]


def test_another_device_keeps_the_web_api(linked, fake, helper):
    fake.routes[("GET", "/me/player")] = (200, OTHER)
    assert linked.get("/api/spotify/now").json()["on_board"] is False
    assert linked.post("/api/spotify/next").status_code == 200
    assert linked.put("/api/spotify/volume", json={"percent": 30}).status_code == 200
    assert helper == []
    assert _player_calls(fake) == [("POST", "/me/player/next"), ("PUT", "/me/player/volume")]


def test_board_commands_do_not_wait_for_a_slow_spotify_read(linked, fake, helper, monkeypatch):
    monkeypatch.setattr(spotify, "settle", SETTLE)
    monkeypatch.setattr(spotify, "SETTLE_S", ())
    linked.get("/api/spotify/now")
    with spotify._now_lock:
        started = time.monotonic()
        assert linked.post("/api/spotify/next").status_code == 200
        assert linked.put("/api/spotify/volume", json={"percent": 50}).status_code == 200
        took = time.monotonic() - started
    assert took < 1
    assert [b["command"] for _, _, b in helper] == ["next", "volume"]


def test_play_pause_previous_map_to_ctl_commands(linked, fake, helper):
    linked.get("/api/spotify/now")
    for path in ("play", "pause", "previous"):
        assert linked.post(f"/api/spotify/{path}").status_code == 200
        linked.get("/api/spotify/now")
    assert [b["command"] for _, _, b in helper] == ["play", "pause", "prev"]
    assert _player_calls(fake) == []


def test_local_volume_updates_the_cached_now(linked, fake, helper, monkeypatch):
    monkeypatch.setattr(spotify, "local_done", spotify._local_done)
    linked.get("/api/spotify/now")
    assert linked.put("/api/spotify/volume", json={"percent": 62}).status_code == 200
    assert linked.get("/api/spotify/now").json()["volume"] == 62


def test_refused_command_falls_back_to_the_web_api(linked, fake, helper, monkeypatch):
    refused = JSONResponse({"detail": "board is not the active device"}, status_code=409)
    monkeypatch.setattr(routes_sound, "helper", lambda *a, **k: refused)
    linked.get("/api/spotify/now")
    assert linked.put("/api/spotify/volume", json={"percent": 30}).status_code == 200
    assert _player_calls(fake) == [("PUT", "/me/player/volume")]
