import time

from app import spotify
from tests.test_spotify import client, creds, data_dir, fake, linked

__all__ = ["client", "creds", "data_dir", "fake", "linked"]


def _track(n):
    return {
        "type": "track",
        "uri": f"spotify:track:t{n}",
        "name": f"Song {n}",
        "duration_ms": 1000 * n,
        "artists": [{"name": f"Band {n}"}],
        "album": {"images": [{"url": f"https://i.scdn.co/{n}", "width": 64, "height": 64}]},
    }


EPISODE = {
    "type": "episode",
    "uri": "spotify:episode:e1",
    "name": "Talk 1",
    "duration_ms": 9000,
    "images": [{"url": "https://i.scdn.co/e1", "width": 64, "height": 64}],
    "show": {"name": "Show"},
}
QUEUE = {"currently_playing": _track(0), "queue": [_track(1), _track(2), EPISODE]}


def test_queue_returns_now_and_next_songs_in_order(linked, fake):
    fake.routes[("GET", "/me/player/queue")] = (200, QUEUE)
    r = linked.get("/api/spotify/queue")
    assert r.status_code == 200
    assert r.json() == {
        "linked": True,
        "now": {
            "uri": "spotify:track:t0",
            "title": "Song 0",
            "artist": "Band 0",
            "cover": "https://i.scdn.co/0",
        },
        "songs": [
            {
                "uri": "spotify:track:t1",
                "title": "Song 1",
                "artist": "Band 1",
                "cover": "https://i.scdn.co/1",
                "duration_ms": 1000,
            },
            {
                "uri": "spotify:track:t2",
                "title": "Song 2",
                "artist": "Band 2",
                "cover": "https://i.scdn.co/2",
                "duration_ms": 2000,
            },
            {
                "uri": "spotify:episode:e1",
                "title": "Talk 1",
                "artist": None,
                "cover": "https://i.scdn.co/e1",
                "duration_ms": 9000,
            },
        ],
    }
    assert fake.count("GET", "/me/player/queue") == 1


def test_queue_with_nothing_playing_is_empty(linked, fake):
    fake.routes[("GET", "/me/player/queue")] = (200, {"currently_playing": None, "queue": []})
    assert linked.get("/api/spotify/queue").json() == {"linked": True, "now": None, "songs": []}


def test_queue_not_linked_answers_like_now(client, creds, fake):
    assert client.get("/api/spotify/queue").json() == client.get("/api/spotify/now").json()
    assert client.get("/api/spotify/queue").json()["linked"] is False
    assert fake.calls == []


def test_queue_rate_limited_waits_out_the_cooldown(linked, fake):
    fake.routes[("GET", "/me/player/queue")] = (429, {"error": {"status": 429}})
    assert linked.get("/api/spotify/queue").status_code == 429
    assert linked.get("/api/spotify/queue").status_code == 429
    assert fake.count("GET", "/me/player/queue") == 1


def test_queue_answers_while_now_lock_is_held(linked, fake):
    fake.routes[("GET", "/me/player/queue")] = (200, QUEUE)
    with spotify._now_lock:
        started = time.monotonic()
        r = linked.get("/api/spotify/queue")
        took = time.monotonic() - started
    assert r.status_code == 200 and len(r.json()["songs"]) == 3
    assert took < 1


def test_sign_in_without_queue_scope_needs_signin(linked, fake):
    token = fake.routes[("POST", spotify.TOKEN_URL)][1]
    fake.routes[("POST", spotify.TOKEN_URL)] = (
        200,
        {**token, "scope": "user-read-playback-state user-modify-playback-state"},
    )
    r = linked.get("/api/spotify/queue")
    assert r.json() == {"linked": True, "needs_signin": True, "songs": []}
    assert fake.count("GET", "/me/player/queue") == 0


def test_sign_in_with_queue_scope_reads_the_queue(linked, fake):
    token = fake.routes[("POST", spotify.TOKEN_URL)][1]
    fake.routes[("POST", spotify.TOKEN_URL)] = (200, {**token, "scope": spotify.SCOPES})
    fake.routes[("GET", "/me/player/queue")] = (200, QUEUE)
    r = linked.get("/api/spotify/queue")
    assert len(r.json()["songs"]) == 3
    assert "needs_signin" not in r.json()
