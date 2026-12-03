import copy
import json
import time

import pytest

from app import events, spotify
from tests.test_spotify import PLAYER, client, creds, data_dir, fake, linked

__all__ = ["client", "creds", "data_dir", "fake", "linked"]

A, B, C, D = (f"spotify:track:t{n}" for n in range(1, 5))


def _track(n):
    return {
        "type": "track",
        "uri": f"spotify:track:t{n}",
        "name": f"Song {n}",
        "duration_ms": 1000,
        "artists": [{"name": "Band"}],
        "album": {"images": []},
    }


def _player(n, context=None, shuffle=False):
    data = copy.deepcopy(PLAYER)
    data["item"]["uri"] = f"spotify:track:t{n}"
    data["context"] = context
    data["shuffle_state"] = shuffle
    return data


PLAYLIST = {"type": "playlist", "uri": "spotify:playlist:abc"}


@pytest.fixture
def board(linked, fake, monkeypatch):
    fake.routes[("GET", "/me/player/queue")] = (
        200,
        {"currently_playing": _track(0), "queue": [_track(n) for n in range(1, 5)]},
    )
    fake.routes[("GET", "/me/player")] = (200, _player(0))
    fake.routes[("PUT", "/me/player/shuffle")] = (204, None)
    sent = []
    monkeypatch.setattr(events, "publish", sent.append)
    linked.sent = sent
    return linked


def _uris(body):
    return [s["uri"] for s in body["songs"]]


def _plays(fake):
    return [
        json.loads(b)["uris"]
        for m, p, q, h, b in fake.calls
        if (m, p) == ("PUT", "/me/player/play")
    ]


def _move(c, uri, start, to):
    return c.post("/api/spotify/queue/move", json={"uri": uri, "from": start, "to": to})


def _ended(c, fake, n, **kw):
    fake.routes[("GET", "/me/player")] = (200, _player(n, **kw))
    return c.get("/api/spotify/now", params={"fresh": True}).json()


def test_move_reorders_and_get_returns_the_board_order(board, fake):
    r = _move(board, C, 2, 0)
    assert r.status_code == 200
    assert _uris(r.json()) == [C, A, B, D] and r.json()["edited"] is True
    again = board.get("/api/spotify/queue").json()
    assert _uris(again) == [C, A, B, D] and again["edited"] is True
    assert _plays(fake) == []
    assert board.sent == ["spotify_changed"]


def test_remove_then_undo_puts_the_song_back(board, fake):
    r = board.post("/api/spotify/queue/remove", json={"uri": B, "index": 1})
    assert _uris(r.json()) == [A, C, D]
    r = board.post("/api/spotify/queue/undo")
    assert _uris(r.json()) == [A, B, C, D]
    assert _plays(fake) == []
    assert board.sent == ["spotify_changed", "spotify_changed"]


def test_song_end_hands_the_board_order_to_spotify_once(board, fake):
    _move(board, C, 2, 0)
    _ended(board, fake, 1)
    _ended(board, fake, 3)
    assert _plays(fake) == [[C, A, B, D]]
    assert _uris(board.get("/api/spotify/queue").json()) == [A, B, D]


def test_next_hands_over_instead_of_skipping(board, fake):
    _move(board, C, 2, 0)
    assert board.post("/api/spotify/next").status_code == 200
    assert _plays(fake) == [[C, A, B, D]]
    assert fake.count("POST", "/me/player/next") == 0


def test_jump_plays_the_song_now_with_the_rest_after_it(board, fake):
    r = board.post("/api/spotify/queue/jump", json={"uri": B, "index": 1})
    assert _plays(fake) == [[B, C, D]]
    assert r.json()["now"]["uri"] == B and _uris(r.json()) == [C, D]
    assert board.sent == ["spotify_changed"]


@pytest.mark.parametrize(
    "path, body",
    [
        ("move", {"uri": A, "from": 2, "to": 0}),
        ("remove", {"uri": A, "index": 3}),
        ("jump", {"uri": D, "index": 0}),
    ],
)
def test_change_to_a_song_not_at_that_index_is_409(board, fake, path, body):
    _move(board, C, 2, 0)
    board.sent.clear()
    r = board.post(f"/api/spotify/queue/{path}", json=body)
    assert r.status_code == 409 and isinstance(r.json()["detail"], str)
    assert _uris(board.get("/api/spotify/queue").json()) == [C, A, B, D]
    assert _plays(fake) == [] and board.sent == []


def test_playlist_handover_adds_the_songs_spotify_did_not_report(board, fake):
    fake.routes[("GET", "/me/player")] = (200, _player(0, PLAYLIST))
    fake.routes[("GET", "/me/player/queue")] = (
        200,
        {"currently_playing": _track(0), "queue": [_track(n) for n in range(1, 21)]},
    )
    fake.routes[("GET", "/playlists/abc/items")] = (
        200,
        {"items": [{"track": _track(n)} for n in range(30)], "next": None},
    )
    board.post("/api/spotify/queue/jump", json={"uri": "spotify:track:t2", "index": 1})
    [uris] = _plays(fake)
    assert uris == [f"spotify:track:t{n}" for n in range(2, 30)]


def test_playlist_is_still_reported_after_a_handover(board, fake):
    board.put("/api/spotify/shown", json=[{"id": "abc", "name": "Road trip", "cover": None}])
    fake.routes[("GET", "/me/player")] = (200, _player(0, PLAYLIST))
    fake.routes[("GET", "/playlists/abc/items")] = (200, {"items": [], "next": None})
    _move(board, C, 2, 0)
    _ended(board, fake, 1, context=PLAYLIST)
    assert _plays(fake) == [[C, A, B, D]]
    now = _ended(board, fake, 3)
    assert now["playlist"] == {"id": "abc", "name": "Road trip"}


@pytest.mark.parametrize("how", ["play-playlist", "shuffle", "other song"])
def test_board_order_is_dropped(board, fake, how):
    fake.routes[("GET", "/me/player/devices")] = (
        200,
        {"devices": [{"id": "dev1", "name": "Home Board", "is_active": True}]},
    )
    _move(board, C, 2, 0)
    if how == "play-playlist":
        board.post("/api/spotify/play-playlist", json={"id": "xyz"})
    elif how == "shuffle":
        board.put("/api/spotify/shuffle", json={"on": True})
    else:
        _ended(board, fake, 9)
    body = board.get("/api/spotify/queue").json()
    assert _uris(body) == [A, B, C, D] and not body.get("edited")


def test_move_answers_while_now_lock_is_held(board, fake):
    with spotify._now_lock:
        started = time.monotonic()
        r = _move(board, C, 2, 0)
        took = time.monotonic() - started
    assert r.status_code == 200 and took < 1


def _playlist_of_30(fake, shuffle=False):
    fake.routes[("GET", "/me/player")] = (200, _player(0, PLAYLIST, shuffle))
    fake.routes[("GET", "/me/player/queue")] = (
        200,
        {"currently_playing": _track(0), "queue": [_track(n) for n in range(1, 21)]},
    )
    fake.routes[("GET", "/playlists/abc/items")] = (
        200,
        {"items": [{"track": _track(n)} for n in range(30)], "next": None},
    )


@pytest.mark.parametrize("shuffle, gone", [(False, 20), (True, 5), (False, 5)])
def test_removed_song_is_not_added_back_from_the_playlist(board, fake, shuffle, gone):
    _playlist_of_30(fake, shuffle)
    uri = f"spotify:track:t{gone}"
    board.post("/api/spotify/queue/remove", json={"uri": uri, "index": gone - 1})
    board.post("/api/spotify/queue/jump", json={"uri": "spotify:track:t1", "index": 0})
    [uris] = _plays(fake)
    assert uri not in uris
    assert len(uris) == len(set(uris)) == 28
    if not shuffle:
        assert uris == [f"spotify:track:t{n}" for n in range(1, 30) if n != gone]


def test_undo_lets_the_song_play_again(board, fake):
    _playlist_of_30(fake)
    board.post("/api/spotify/queue/remove", json={"uri": "spotify:track:t20", "index": 19})
    board.post("/api/spotify/queue/undo")
    board.post("/api/spotify/queue/jump", json={"uri": "spotify:track:t1", "index": 0})
    [uris] = _plays(fake)
    assert uris == [f"spotify:track:t{n}" for n in range(1, 30)]


@pytest.mark.parametrize("how", ["next", "song end"])
def test_removed_songs_stay_out_at_next_and_song_end(board, fake, how):
    _playlist_of_30(fake, True)
    board.post("/api/spotify/queue/remove", json={"uri": "spotify:track:t1", "index": 0})
    board.post("/api/spotify/queue/remove", json={"uri": "spotify:track:t5", "index": 3})
    if how == "next":
        board.post("/api/spotify/next")
    else:
        _ended(board, fake, 1, context=PLAYLIST, shuffle=True)
    [uris] = _plays(fake)
    assert "spotify:track:t1" not in uris and "spotify:track:t5" not in uris
    assert uris[0] == "spotify:track:t2" and len(uris) == len(set(uris)) == 27


def test_all_songs_removed_from_a_playlist_carries_on_with_the_rest(board, fake):
    _playlist_of_30(fake)
    for n in range(1, 21):
        board.post("/api/spotify/queue/remove", json={"uri": f"spotify:track:t{n}", "index": 0})
    _ended(board, fake, 1, context=PLAYLIST)
    assert _plays(fake) == [[f"spotify:track:t{n}" for n in range(21, 30)]]
    assert fake.count("PUT", "/me/player/pause") == 0


@pytest.mark.parametrize("how", ["next", "song end"])
def test_all_songs_removed_pauses_instead_of_playing_a_removed_one(board, fake, how):
    fake.routes[("PUT", "/me/player/pause")] = (204, None)
    for uri in (A, B, C, D):
        board.post("/api/spotify/queue/remove", json={"uri": uri, "index": 0})
    if how == "next":
        assert board.post("/api/spotify/next").status_code == 200
    else:
        _ended(board, fake, 1)
    assert _plays(fake) == []
    assert fake.count("PUT", "/me/player/pause") == 1
    assert fake.count("POST", "/me/player/next") == 0
    assert not board.get("/api/spotify/queue").json().get("edited")


@pytest.mark.parametrize("how", ["unlink", "nothing playing"])
def test_board_order_is_dropped_when_unlinked_or_idle(board, fake, how):
    _move(board, C, 2, 0)
    if how == "unlink":
        spotify.forget()
    else:
        fake.routes[("GET", "/me/player")] = (204, None)
        board.get("/api/spotify/now", params={"fresh": True})
    assert spotify._order["o"] is None


def test_playlist_handover_reads_every_page(board, fake):
    _playlist_of_30(fake)
    fake.routes[("GET", "/playlists/abc/items")] = (
        200,
        {
            "items": [{"track": _track(n)} for n in range(25)],
            "next": spotify.API_URL + "/page2",
        },
    )
    fake.routes[("GET", "/page2")] = (
        200,
        {"items": [{"track": _track(n)} for n in range(25, 30)], "next": None},
    )
    board.post("/api/spotify/queue/jump", json={"uri": "spotify:track:t1", "index": 0})
    [uris] = _plays(fake)
    assert uris == [f"spotify:track:t{n}" for n in range(1, 30)]


@pytest.mark.parametrize("name, query", [("Home Board", {"device_id": ["dev1"]}), ("Phone", {})])
def test_handover_targets_the_board_or_the_active_device(board, fake, name, query):
    player = _player(0)
    player["device"] = {"id": "dev1", "name": name}
    fake.routes[("GET", "/me/player")] = (200, player)
    board.post("/api/spotify/queue/jump", json={"uri": B, "index": 1})
    [sent] = [q for m, p, q, h, b in fake.calls if (m, p) == ("PUT", "/me/player/play")]
    assert sent == query


def test_jump_asks_for_a_recheck(board, monkeypatch):
    asked = []
    monkeypatch.setattr(spotify, "settle", lambda d, publish, last=None: asked.append(last))
    board.post("/api/spotify/queue/jump", json={"uri": B, "index": 1})
    assert len(asked) == 1


FORBIDDEN = (403, {"error": {"status": 403, "message": "Forbidden"}})
NOT_FOUND = (404, {"error": {"status": 404, "message": "Resource not found"}})


@pytest.mark.parametrize("error", [FORBIDDEN, NOT_FOUND])
def test_next_after_a_move_works_when_the_playlist_songs_fail(board, fake, caplog, error):
    fake.routes[("GET", "/me/player")] = (200, _player(0, PLAYLIST))
    fake.routes[("GET", "/playlists/abc/items")] = error
    _move(board, C, 2, 0)
    with caplog.at_level("WARNING"):
        assert board.post("/api/spotify/next").status_code == 200
    assert _plays(fake) == [[C, A, B, D]]
    status, body = error
    warned = [r.getMessage() for r in caplog.records if "playlist songs failed" in r.getMessage()]
    assert len(warned) == 1
    assert str(status) in warned[0] and body["error"]["message"] in warned[0]
    assert spotify._order["o"]["full"] is False


def test_jump_works_when_the_playlist_songs_fail(board, fake):
    fake.routes[("GET", "/me/player")] = (200, _player(0, PLAYLIST))
    fake.routes[("GET", "/playlists/abc/items")] = FORBIDDEN
    r = board.post("/api/spotify/queue/jump", json={"uri": B, "index": 1})
    assert r.status_code == 200
    assert _plays(fake) == [[B, C, D]]


def test_a_later_handover_tries_the_playlist_songs_again(board, fake):
    fake.routes[("GET", "/me/player")] = (200, _player(0, PLAYLIST))
    fake.routes[("GET", "/playlists/abc/items")] = FORBIDDEN
    _move(board, C, 2, 0)
    board.post("/api/spotify/next")
    fake.routes[("GET", "/playlists/abc/items")] = (
        200,
        {"items": [{"item": _track(n)} for n in range(6)], "next": None},
    )
    spotify._order["o"]["grace"] = 0
    board.post("/api/spotify/queue/jump", json={"uri": B, "index": 1})
    assert _plays(fake)[-1] == [B, D, "spotify:track:t5"]
    assert fake.count("GET", "/playlists/abc/items") == 2


def test_playlist_rest_reads_the_current_items_shape(fake, linked, data_dir):
    fake.routes[("GET", "/playlists/abc/items")] = (
        200,
        {
            "items": [{"is_local": False, "item": _track(n)} for n in range(6)],
            "next": None,
        },
    )
    o = {"playlist": {"id": "abc"}, "now": {"uri": A}, "removed": [], "shuffle": False}
    rest = spotify._playlist_rest(data_dir, o, [{"uri": B}])
    assert [s["uri"] for s in rest] == [C, D, "spotify:track:t5"]


def test_spotify_error_on_a_command_is_logged(board, fake, caplog):
    fake.routes[("POST", "/me/player/next")] = (
        500,
        {"error": {"status": 500, "message": "Server broke"}},
    )
    with caplog.at_level("WARNING"):
        r = board.post("/api/spotify/next")
    assert r.status_code == 502
    lines = [r.getMessage() for r in caplog.records if r.name == "app.routes_spotify"]
    assert len(lines) == 1 and "502" in lines[0] and "Server broke" in lines[0]


def test_next_after_a_move_works_when_spotify_drops_the_playlist_songs_request(
    board, fake, monkeypatch
):
    def drop(method, url, headers, body):
        if "/playlists/abc/items" in url:
            raise OSError("connection reset")
        return fake(method, url, headers, body)

    fake.routes[("GET", "/me/player")] = (200, _player(0, PLAYLIST))
    _move(board, C, 2, 0)
    monkeypatch.setattr(spotify, "fetch", drop)
    assert board.post("/api/spotify/next").status_code == 200
    assert _plays(fake) == [[C, A, B, D]]
    assert spotify._order["o"]["full"] is False


def test_no_active_device_on_a_command_is_not_logged(board, fake, caplog):
    fake.routes[("POST", "/me/player/next")] = FORBIDDEN
    with caplog.at_level("WARNING"):
        assert board.post("/api/spotify/next").status_code == 409
    assert [r for r in caplog.records if r.name == "app.routes_spotify"] == []


def test_spotify_timeout_on_a_command_is_503_and_logged(board, fake, monkeypatch, caplog):
    def timeout(method, url, headers, body):
        if "/me/player/next" in url:
            raise TimeoutError("timed out")
        return fake(method, url, headers, body)

    monkeypatch.setattr(spotify, "fetch", timeout)
    with caplog.at_level("WARNING"):
        r = board.post("/api/spotify/next")
    assert r.status_code == 503
    assert r.json() == {"detail": "spotify unreachable"}
    lines = [x.getMessage() for x in caplog.records if x.name == "app.routes_spotify"]
    assert len(lines) == 1 and "unreachable" in lines[0] and "timed out" in lines[0]
