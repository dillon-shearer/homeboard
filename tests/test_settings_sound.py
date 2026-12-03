import datetime
import json

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app import routes_sound, spotify
from app.main import create_app
from tests.chrome import needs_chrome, phone_overflow
from tests.test_lists_page import _wait

PLAYLISTS = [
    {"id": "p1", "name": "Morning", "cover": None, "tracks": 10},
    {"id": "p2", "name": "Dinner", "cover": "https://i.scdn.co/2", "tracks": 5},
    {"id": "p3", "name": "Party", "cover": None, "tracks": 20},
]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


def _fake(
    monkeypatch, linked=True, helper_status=200, reason="not linked", rows=PLAYLISTS, resign=False
):
    def now(data_dir):
        if not linked:
            raise spotify.NotLinked(reason)
        return {"linked": True, "playing": True, "track": "Song", "artist": "Band"}

    def lists(data_dir):
        if not linked:
            raise spotify.NotLinked("not linked")
        return rows

    def helper(method, path, timeout=5):
        if helper_status == 503:
            return JSONResponse({"detail": "helper down"}, status_code=503)
        return JSONResponse({"speaker": {"connected": True, "name": "Soundbar"}})

    def queue(data_dir):
        if resign:
            return {"linked": True, "needs_signin": True, "songs": []}
        return {"linked": True, "now": None, "songs": []}

    monkeypatch.setattr(spotify, "now_playing", now)
    monkeypatch.setattr(spotify, "queue", queue)
    monkeypatch.setattr(spotify, "playlists", lists)
    monkeypatch.setattr(routes_sound, "helper", helper)


def _open(chrome, server):
    chrome.size(390, 844)
    chrome.send("Page.navigate", {"url": f"{server}/admin/settings"})


SAVED = """(() => {{
  const x = new XMLHttpRequest();
  x.open('GET', '/api/spotify/shown', false);
  x.send();
  return JSON.parse(x.responseText).map(r => r.id).join(',') === '{}';
}})()"""


def _sent(chrome):
    return json.loads(chrome.eval("JSON.stringify(window.__sent)"))


def test_settings_page_has_sound_group_with_its_controls(client):
    page = client.get("/admin/settings").text
    group = page[page.index('id="group-sound"') : page.index('id="group-board"')]
    for el in (
        "spotify-login",
        "spotify-unlink",
        "speaker-connect",
        "speaker-disconnect",
        "idle-minutes",
        "playlists",
    ):
        assert f'id="{el}"' in group, el
    assert 'href="/api/spotify/login"' in group and ">Sign in to Spotify<" in group
    assert 'min="1" max="120"' in group
    assert 'id="unlink-dialog"' in page
    assert "/static/settings_sound.js?v=" in page and "/static/sound.css?v=" in page


@needs_chrome
def test_ticking_two_playlists_puts_them_in_page_order(chrome, server, monkeypatch):
    _fake(monkeypatch)
    _open(chrome, server)
    _wait(chrome, "document.querySelectorAll('#playlists input').length === 3")
    state = chrome.eval("document.getElementById('spotify-state').textContent")
    chrome.eval("document.querySelector('#playlists input[data-id=\"p3\"]').click()")
    chrome.eval("document.querySelector('#playlists input[data-id=\"p1\"]').click()")
    count = chrome.eval("document.getElementById('shown-count').textContent")
    _wait(chrome, "window.__sent.length === 2 && window.__inflight === 0")
    sent = _sent(chrome)
    _wait(chrome, SAVED.format("p1,p3"))
    chrome.eval("window.__old = true")
    chrome.send("Page.reload")
    _wait(chrome, "!window.__old && document.querySelectorAll('#playlists input').length === 3")
    checked = chrome.eval(
        "[...document.querySelectorAll('#playlists input')].filter(b => b.checked)"
        ".map(b => b.dataset.id).join(',')"
    )
    errors = chrome.eval("window.__errors")
    assert state == "Linked to Spotify"
    assert count == "Shown on the board: 2"
    assert sent[-1]["method"] == "PUT" and sent[-1]["url"] == "/api/spotify/shown"
    assert [p["id"] for p in sent[-1]["body"]] == ["p1", "p3"]
    assert checked == "p1,p3"
    assert errors == []


VISIBLE = (
    "[...document.querySelectorAll('#playlists li')].filter(li => li.offsetParent !== null)"
    ".map(li => li.querySelector('input').dataset.id).join(',')"
)
SHOW_ALL = "document.querySelector('#playlists + .show-all')"


@needs_chrome
def test_long_playlist_list_shows_five_ticked_first_and_saves_every_tick(
    chrome, server, monkeypatch
):
    rows = [{"id": f"q{n}", "name": f"List {n}", "cover": None, "tracks": 1} for n in range(1, 13)]
    _fake(monkeypatch, rows=rows)
    _open(chrome, server)
    _wait(chrome, "document.querySelectorAll('#playlists input').length === 12")
    chrome.eval(
        "(() => { const x = new XMLHttpRequest(); x.open('PUT', '/api/spotify/shown', false);"
        " x.setRequestHeader('Content-Type', 'application/json');"
        " x.send(JSON.stringify([{id: 'q4', name: 'List 4'}, {id: 'q9', name: 'List 9'}])); })()"
    )
    chrome.eval("window.__old = true")
    chrome.send("Page.reload")
    _wait(chrome, "!window.__old && document.querySelectorAll('#playlists input').length === 12")
    closed = chrome.eval(VISIBLE)
    label = chrome.eval(f"{SHOW_ALL}.textContent")
    chrome.eval("document.querySelector('#playlists input[data-id=\"q1\"]').click()")
    _wait(chrome, "window.__sent.length === 1 && window.__inflight === 0")
    chrome.eval(f"{SHOW_ALL}.click()")
    opened = chrome.eval(VISIBLE).split(",")
    open_label = chrome.eval(f"{SHOW_ALL}.textContent")
    chrome.eval("document.querySelector('#playlists input[data-id=\"q12\"]').click()")
    _wait(chrome, "window.__sent.length === 2 && window.__inflight === 0")
    chrome.eval(f"{SHOW_ALL}.click()")
    again = chrome.eval(VISIBLE)
    sent = _sent(chrome)
    assert closed == "q4,q9,q1,q2,q3"
    assert label == "Show all (12)"
    assert len(opened) == 12 and open_label == "Show fewer"
    assert [p["id"] for p in sent[0]["body"]] == ["q4", "q9", "q1"]
    assert [p["id"] for p in sent[1]["body"]] == ["q4", "q9", "q1", "q12"]
    assert again == "q4,q9,q1,q12,q2"
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_idle_stepper_puts_setting_and_refuses_out_of_range(chrome, server, monkeypatch):
    _fake(monkeypatch)
    _open(chrome, server)
    _wait(chrome, "document.getElementById('idle-minutes').value !== ''")
    start = int(chrome.eval("document.getElementById('idle-minutes').value"))

    def typed(v):
        chrome.eval(
            f"(i => {{ i.focus(); i.value = {json.dumps(v)};"
            " i.dispatchEvent(new Event('input')); })"
            "(document.getElementById('idle-minutes'))"
        )

    typed("0")
    typed("121")
    waiting = chrome.eval("__test.waiting(400)")
    refused = _sent(chrome)
    error = chrome.eval("document.getElementById('settings-error').textContent")
    typed("30")
    chrome.eval("__test.fire(400)")
    _wait(chrome, "window.__sent.length === 1 && window.__inflight === 0")
    chrome.eval("document.getElementById('idle-minutes').blur()")
    chrome.eval(
        "(i => { i.value = 120; })(document.getElementById('idle-minutes'));"
        "document.getElementById('idle-minutes-plus').click()"
    )
    top = chrome.eval("document.getElementById('idle-minutes').value")
    chrome.eval("__test.fire(400)")
    _wait(chrome, "window.__sent.length === 2")
    sent = _sent(chrome)
    assert start == 10
    assert waiting == 0 and refused == []
    assert "1 to 120" in error
    assert sent[0] == {
        "method": "PUT",
        "url": "/api/settings",
        "body": {"speaker_idle_minutes": 30},
    }
    assert top == "120"
    assert sent[1]["body"] == {"speaker_idle_minutes": 120}


@needs_chrome
def test_helper_down_shows_helper_not_running(chrome, server, monkeypatch):
    _fake(monkeypatch, linked=False, helper_status=503)
    _open(chrome, server)
    speaker = _wait(
        chrome,
        "(t => t === 'Sound service not running' && t)"
        "(document.getElementById('speaker-state').textContent)",
    )
    note = _wait(
        chrome,
        "(t => t === 'Sign in to Spotify first' && t)"
        "(document.getElementById('playlists-note').textContent)",
    )
    login = chrome.eval("!document.getElementById('spotify-login').hidden")
    chrome.eval("document.getElementById('speaker-connect').click()")
    _wait(chrome, "window.__sent.length === 1 && window.__inflight === 0")
    _wait(chrome, "!document.getElementById('speaker-connect').disabled")
    after = _wait(
        chrome,
        "(t => t !== 'Connecting...' && t)(document.getElementById('speaker-state').textContent)",
    )
    errors = chrome.eval("window.__errors")
    assert speaker == "Sound service not running"
    assert note == "Sign in to Spotify first"
    assert login is True
    assert after == "Sound service not running"
    assert errors == []


@needs_chrome
def test_no_credentials_shows_setup_line_and_no_button(chrome, server, monkeypatch):
    _fake(monkeypatch, linked=False, reason="no credentials")
    _open(chrome, server)
    state = _wait(
        chrome,
        "(t => t.startsWith('Spotify is not') && t)"
        "(document.getElementById('spotify-state').textContent)",
    )
    buttons = chrome.eval(
        "[document.getElementById('spotify-login').hidden,"
        " document.getElementById('spotify-unlink').hidden]"
    )
    errors = chrome.eval("window.__errors")
    assert state == "Spotify is not set up on the Pi yet. See PI_SETUP.md, Spotify."
    assert buttons == [True, True]
    assert errors == []


def _expires_in(monkeypatch, days):
    date = (datetime.date.today() + datetime.timedelta(days=days)).isoformat()

    def helper(method, path, timeout=5):
        return JSONResponse(
            {"speaker": {"connected": True, "name": "Soundbar"}, "soloist_expires": date}
        )

    monkeypatch.setattr(routes_sound, "helper", helper)
    return date


@needs_chrome
def test_settings_warns_before_the_build_runs_out(chrome, server, monkeypatch):
    _fake(monkeypatch)
    date = _expires_in(monkeypatch, 5)
    _open(chrome, server)
    text = _wait(
        chrome,
        "(w => !w.hidden && w.textContent)(document.getElementById('soloist-warning'))",
    )
    assert date in text
    assert "sudo bash /opt/homeboard/deploy/install.sh --update-soloist" in text


@needs_chrome
def test_settings_has_no_warning_far_from_expiry(chrome, server, monkeypatch):
    _fake(monkeypatch)
    _expires_in(monkeypatch, 60)
    _open(chrome, server)
    _wait(
        chrome,
        "(t => t === 'Connected to Soundbar' && t)"
        "(document.getElementById('speaker-state').textContent)",
    )
    assert chrome.eval("document.getElementById('soloist-warning').hidden") is True


@needs_chrome
def test_sign_in_without_queue_scope_asks_to_sign_in_again(chrome, server, monkeypatch):
    _fake(monkeypatch, resign=True)
    _open(chrome, server)
    line = _wait(
        chrome,
        "(e => !e.hidden && e.textContent)(document.getElementById('spotify-resign'))",
    )
    login = chrome.eval("document.getElementById('spotify-login').hidden")
    assert line == "Sign in to Spotify again to show the queue."
    assert login is False
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_settings_page_fits_320_wide(chrome, server, monkeypatch):
    _fake(monkeypatch)
    chrome.touch(True, 5)
    chrome.size(320, 800)
    chrome.send("Page.navigate", {"url": f"{server}/admin/settings"})
    _wait(chrome, "document.querySelectorAll('#playlists li').length > 0")
    _wait(chrome, "document.getElementById('idle-minutes').value !== ''")
    assert phone_overflow(chrome) == []
    chrome.eval("document.getElementById('restart').click()")
    assert phone_overflow(chrome) == []


@needs_chrome
def test_failed_playlist_save_puts_the_ticks_back(chrome, server, monkeypatch):
    _fake(monkeypatch)
    _open(chrome, server)
    _wait(chrome, "document.querySelectorAll('#playlists input').length === 3")
    chrome.eval(
        "(real => { window.fetch = (u, o) => o && o.method === 'PUT'"
        " ? Promise.resolve(new Response('{}', {status: 500})) : real(u, o); })(window.fetch)"
    )
    chrome.eval("document.querySelector('#playlists input[data-id=\"p2\"]').click()")
    error = _wait(chrome, "document.getElementById('settings-error').textContent")
    _wait(chrome, "!document.querySelector('#playlists input[data-id=\"p2\"]').checked")
    assert error == "Could not save the playlists. Try again."
