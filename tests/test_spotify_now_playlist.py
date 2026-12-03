import copy

import pytest

from app import spotify
from tests.test_spotify import PLAYER, client, creds, data_dir, fake, linked

__all__ = ["client", "creds", "data_dir", "fake", "linked"]


def player(context):
    data = copy.deepcopy(PLAYER)
    data["context"] = context
    return data


@pytest.fixture
def shown(linked):
    linked.put("/api/spotify/shown", json=[{"id": "abc", "name": "Road trip", "cover": None}])
    return linked


def test_playlist_context_names_the_shown_playlist_without_extra_calls(shown, fake):
    fake.routes[("GET", "/me/player")] = (
        200,
        player({"type": "playlist", "uri": "spotify:playlist:abc"}),
    )
    body = shown.get("/api/spotify/now").json()
    assert body["playlist"] == {"id": "abc", "name": "Road trip"}
    assert body["track"] == "Song One"
    assert fake.paths().count(("GET", "/me/player")) == 1
    assert [p for m, p in fake.paths() if "playlist" in p] == []


@pytest.mark.parametrize(
    "reply, expected",
    [
        (player({"type": "playlist", "uri": "spotify:playlist:zzz"}), {"id": "zzz", "name": None}),
        (player({"type": "album", "uri": "spotify:album:x"}), None),
        (player(None), None),
        (None, None),
    ],
)
def test_playlist_unknown_or_absent(shown, fake, reply, expected):
    fake.routes[("GET", "/me/player")] = (204, None) if reply is None else (200, reply)
    assert shown.get("/api/spotify/now").json()["playlist"] == expected


def test_settle_publishes_when_only_the_playlist_changes(monkeypatch):
    now = {
        "track": "Song One",
        "stale": False,
        "playlist": {"id": "abc", "name": None},
    }
    monkeypatch.setattr(spotify, "now_playing", lambda d, fresh=False: now)
    sent = []
    job = {"data_dir": None, "publish": sent.append, "last": spotify._seen(now)}
    spotify._settle_check(job)
    assert sent == []
    now["playlist"] = {"id": "def", "name": None}
    spotify._settle_check(job)
    assert sent == ["spotify_changed"]
