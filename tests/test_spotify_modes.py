from app import spotify
from tests.test_spotify import PLAYER, client, creds, data_dir, fake, linked
from tests.test_spotify_local import _player_calls, helper

__all__ = ["client", "creds", "data_dir", "fake", "helper", "linked"]

OTHER = {
    **PLAYER,
    "shuffle_state": True,
    "repeat_state": "track",
    "device": {"id": "ph", "name": "Phone", "is_active": True, "volume_percent": 40},
}


def _web(fake):
    for path in ("/me/player/shuffle", "/me/player/repeat", "/me/player/seek"):
        fake.routes[("PUT", path)] = (204, None)
    fake.routes[("GET", "/me/player")] = (200, OTHER)


def _sent(fake):
    return [(p, q) for m, p, q, *_ in fake.calls if m == "PUT" and p.startswith("/me/player/")]


def test_now_maps_spotify_repeat_states(linked, fake):
    for state, mode in (("context", "all"), ("track", "one")):
        fake.routes[("GET", "/me/player")] = (
            200,
            {**PLAYER, "shuffle_state": True, "repeat_state": state},
        )
        now = linked.get("/api/spotify/now?fresh=1").json()
        assert now["shuffle"] is True and now["repeat"] == mode


def test_settle_sees_a_shuffle_or_repeat_change():
    playing = spotify._shape(PLAYER)
    assert spotify._seen(playing) != spotify._seen({**playing, "shuffle": True})
    assert spotify._seen(playing) != spotify._seen({**playing, "repeat": "one"})


def test_shuffle_repeat_seek_go_to_the_web_api(linked, fake, helper):
    _web(fake)
    linked.get("/api/spotify/now")
    assert linked.put("/api/spotify/shuffle", json={"on": True}).status_code == 200
    assert linked.put("/api/spotify/repeat", json={"mode": "one"}).status_code == 200
    assert linked.put("/api/spotify/seek", json={"ms": 30000}).status_code == 200
    assert helper == []
    assert _sent(fake) == [
        ("/me/player/shuffle", {"state": ["true"]}),
        ("/me/player/repeat", {"state": ["track"]}),
        ("/me/player/seek", {"position_ms": ["30000"]}),
    ]


def test_shuffle_repeat_seek_on_the_board_go_to_soloist(linked, fake, helper):
    linked.get("/api/spotify/now")
    assert linked.put("/api/spotify/shuffle", json={"on": True}).status_code == 200
    assert linked.put("/api/spotify/repeat", json={"mode": "all"}).status_code == 200
    assert linked.put("/api/spotify/seek", json={"ms": 30000}).status_code == 200
    assert [b for _, _, b in helper] == [
        {"command": "shuffle", "value": "on"},
        {"command": "repeat", "value": "context"},
        {"command": "seek", "value": 30000},
    ]
    assert _player_calls(fake) == []


def test_bad_repeat_mode_or_seek_is_refused(linked, fake, helper):
    assert linked.put("/api/spotify/repeat", json={"mode": "sideways"}).status_code == 422
    assert linked.put("/api/spotify/seek", json={"ms": -1}).status_code == 422
    assert helper == [] and _player_calls(fake) == []
