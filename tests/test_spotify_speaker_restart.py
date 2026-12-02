import json

import pytest
from fastapi.testclient import TestClient

from app import spotify
from app.main import create_app
from tests.test_spotify import FakeSpotify

BOARD = {"id": "hb", "name": "Home Board", "is_active": False}
EMPTY = (200, {"devices": []})
PRESENT = (200, {"devices": [BOARD]})


@pytest.fixture
def linked(tmp_path, monkeypatch):
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "cid")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "secret")
    monkeypatch.setattr(spotify, "DEVICE_WAIT_S", 0.05)
    monkeypatch.setattr(spotify, "DEVICE_POLL_S", 0.01)
    monkeypatch.setattr(spotify, "RESTART_WAIT_S", 0.05)
    fake = FakeSpotify()
    fake.routes[("GET", "/me/player/devices")] = EMPTY
    monkeypatch.setattr(spotify, "fetch", fake)
    restarts = []
    monkeypatch.setattr(spotify, "restart_speaker", lambda: restarts.append(1) or True)
    spotify.forget()
    with TestClient(create_app(tmp_path)) as client:
        spotify.token_path(tmp_path).write_text(json.dumps({"refresh_token": "ref"}))
        yield client, fake, restarts
    spotify.forget()


def test_missing_speaker_is_restarted_once_then_the_playlist_plays(linked, monkeypatch):
    client, fake, restarts = linked

    def restart():
        restarts.append(1)
        fake.routes[("GET", "/me/player/devices")] = PRESENT
        return True

    monkeypatch.setattr(spotify, "restart_speaker", restart)
    r = client.post("/api/spotify/play-playlist", json={"id": "p1"})
    assert r.status_code == 200, r.text
    assert len(restarts) == 1
    play = [c for c in fake.calls if c[:2] == ("PUT", "/me/player/play")]
    assert json.loads(play[-1][4]) == {"context_uri": "spotify:playlist:p1"}
    assert play[-1][2]["device_id"] == ["hb"]


def test_speaker_gone_for_good_says_try_again_and_restarts_once_in_5_minutes(linked, monkeypatch):
    client, fake, restarts = linked
    for _ in range(2):
        r = client.post("/api/spotify/play-playlist", json={"id": "p1"})
        assert r.status_code == 409
        assert r.json() == {"detail": "Could not reach the Home Board speaker. Try again."}
    assert len(restarts) == 1
    assert fake.count("PUT", "/me/player/play") == 0
    clock = spotify._clock
    monkeypatch.setattr(spotify, "_clock", lambda: clock() + spotify.RESTART_EVERY_S)
    client.post("/api/spotify/play-playlist", json={"id": "p1"})
    assert len(restarts) == 2


def test_device_reports_found_and_active_from_a_cached_list(linked, monkeypatch):
    client, fake, _ = linked
    assert client.get("/api/spotify/device").json() == {"found": False, "active": False}
    fake.routes[("GET", "/me/player/devices")] = (200, {"devices": [{**BOARD, "is_active": True}]})
    assert client.get("/api/spotify/device").json() == {"found": False, "active": False}
    assert fake.count("GET", "/me/player/devices") == 1
    clock = spotify._clock
    monkeypatch.setattr(spotify, "_clock", lambda: clock() + spotify.DEVICE_EVERY_S)
    assert client.get("/api/spotify/device").json() == {"found": True, "active": True}
