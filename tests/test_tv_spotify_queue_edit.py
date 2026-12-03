import threading

import pytest

from app import events, spotify
from tests.chrome import needs_chrome
from tests.test_tv_screen import (  # noqa: F401
    SP_QUEUE,
    _json,
    _settings,
    _show_screen,
    _sp_card,
    _sp_setup,
    _touch,
    _until,
    fake,
)

QUEUE = """JSON.stringify((() => {
  const d = %s;
  const ul = d && d.querySelector('.sp-queue:not([hidden])');
  if (!ul) return null;
  const rows = [...ul.querySelectorAll('li.sp-qrow')];
  const mid = n => { const b = n.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; };
  const box = ul.getBoundingClientRect();
  const msg = d.querySelector('.sp-msg');
  return {texts: rows.map(r => r.textContent), scroll: ul.scrollTop, list: [box.top, box.bottom],
    grips: rows.map(r => mid(r.querySelector('.sp-grip'))), songs: rows.map(r => mid(r.querySelector('.sp-qsong'))),
    xs: rows.map(r => mid(r.querySelector('[data-sp="remove"]'))), msg: msg ? msg.textContent : null,
    undo: !!d.querySelector('.sp-msg [data-sp="undo"]'), held: !!d.querySelector('.sp-queue .held'),
    album: d.querySelector('.sp-album') ? d.querySelector('.sp-album').textContent : null};
})())"""

PAGE = QUEUE % "document"
FRAME = QUEUE % "document.getElementById('channel').contentDocument"

SENT = "JSON.stringify(window.__sent.filter(s => s.url.indexOf('/api/spotify/queue/') === 0))"


def _text(song):
    return f"{song['title']} - {song['artist']}"


class Edits:
    def __init__(self, fake_api, monkeypatch):
        self.fake = fake_api
        self.calls = []
        self.fail = {}
        self.gate = threading.Event()
        self.gate.set()
        self.undo_song = None
        for name in ("move", "remove", "undo", "jump"):
            monkeypatch.setattr(spotify, name, self._route(name))

    def _route(self, name):
        def route(data_dir, *args):
            self.calls.append((name, args))
            assert self.gate.wait(30)
            if name in self.fail:
                raise spotify.SpotifyError(self.fail[name], "nope")
            songs = list(self.fake.queue["songs"])
            if name == "move":
                _uri, start, to = args
                songs.insert(to, songs.pop(start))
            elif name == "remove":
                self.undo_song = (args[1], songs.pop(args[1]))
            elif name == "undo":
                songs.insert(*self.undo_song)
            else:
                songs = songs[args[1] + 1 :]
            self.fake.queue = {"linked": True, "now": None, "songs": songs}
            return {**self.fake.queue, "edited": True}

        return route


@pytest.fixture
def edits(fake, monkeypatch):  # noqa: F811
    return Edits(fake, monkeypatch)


def _open(chrome, server):
    ids = _sp_setup(server, sizes=[(2, 2)])
    chrome.size(1024, 600)
    chrome.touch(True)
    _show_screen(server, ids[(2, 2)])
    chrome.send("Page.navigate", {"url": f"{server}/tv"})
    return ids[(2, 2)]


def _drag(chrome, start, stops):
    _touch(chrome, "touchStart", [{"x": start[0], "y": start[1]}])
    for x, y in stops:
        _touch(chrome, "touchMove", [{"x": x, "y": y}])


def _path(start, end, steps=6):
    return [
        (start[0] + (end[0] - start[0]) * i / steps, start[1] + (end[1] - start[1]) * i / steps)
        for i in range(1, steps + 1)
    ]


def _queue(chrome, ready, expr=PAGE):
    out = _until(lambda: _json(chrome, expr), lambda o: o and ready(o))
    assert out and ready(out), out
    return out


@needs_chrome
def test_drag_handle_moves_a_song_at_once_and_goes_back_on_failure(chrome, server, fake, edits):  # noqa: F811
    _open(chrome, server)
    first = _queue(chrome, lambda o: len(o["texts"]) == 3)
    grip, top = first["grips"][2], first["grips"][0]
    edits.gate.clear()
    _drag(chrome, grip, _path(grip, (grip[0], top[1] - 20)))
    during = _queue(chrome, lambda o: o["held"])
    chrome.eval("window.__heldRow = document.querySelector('.sp-queue .held')")
    heard = chrome.eval("window.__test.heard('spotify_changed')")
    fake.now = {**fake.now, "album": "Another album"}
    events.publish("spotify_changed")
    chrome.wait(f"window.__test.heard('spotify_changed') > {heard} && !window.__inflight")
    chrome.run("new Promise(r => setTimeout(() => r(true), 50))")
    kept = _json(chrome, PAGE)
    still = chrome.eval("window.__heldRow.isConnected")
    _touch(chrome, "touchEnd", [])
    moved = _queue(chrome, lambda o: not o["held"] and o["texts"][0] == _text(SP_QUEUE[2]))
    edits.gate.set()
    after = _queue(chrome, lambda o: o["album"] == "Another album")
    sent = _json(chrome, SENT)
    chrome.wait("window.__inflight === 0")

    edits.fail["move"] = 502
    grip, top = after["grips"][2], after["grips"][0]
    _drag(chrome, grip, _path(grip, (grip[0], top[1] - 20)))
    _touch(chrome, "touchEnd", [])
    failed = _queue(chrome, lambda o: o["msg"] == "Could not move the song. Try again.")
    errors = chrome.eval("window.__errors")
    assert during["scroll"] == 0 and kept["scroll"] == 0
    assert still is True and kept["album"] == "Abbey Road" and kept["held"]
    assert moved["texts"] == [_text(SP_QUEUE[i]) for i in (2, 0, 1)]
    assert sent == [
        {
            "method": "POST",
            "url": "/api/spotify/queue/move",
            "body": {"uri": "u3", "from": 2, "to": 0},
        }
    ]
    assert failed["texts"] == moved["texts"]
    assert errors == []


@needs_chrome
def test_dragging_to_the_bottom_edge_scrolls_a_long_queue(chrome, server, fake, edits):  # noqa: F811
    fake.queue = {
        "linked": True,
        "songs": [{**SP_QUEUE[i % 3], "uri": f"s{i}", "title": f"Song {i}"} for i in range(30)],
    }
    _open(chrome, server)
    first = _queue(chrome, lambda o: len(o["texts"]) == 30)
    grip, bottom = first["grips"][0], first["list"][1]
    in_view = sum(1 for g in first["grips"] if g[1] < bottom)
    half = (grip[0], (grip[1] + bottom) / 2)
    _drag(chrome, grip, _path(grip, half, 3))
    middle = _queue(chrome, lambda o: o["held"])
    for x, y in _path(half, (grip[0], bottom - 5), 3):
        _touch(chrome, "touchMove", [{"x": x, "y": y}])
    scrolled = _queue(chrome, lambda o: o["scroll"] > 100)
    _touch(chrome, "touchEnd", [])
    _queue(chrome, lambda o: not o["held"])
    sent = _until(lambda: _json(chrome, SENT), bool)
    assert middle["scroll"] == 0
    assert scrolled["scroll"] > 100
    assert sent[0]["body"]["uri"] == "s0" and sent[0]["body"]["from"] == 0
    assert sent[0]["body"]["to"] >= in_view


@needs_chrome
def test_x_removes_with_undo_and_a_tap_jumps(chrome, server, fake, edits):  # noqa: F811
    _open(chrome, server)
    first = _queue(chrome, lambda o: len(o["texts"]) == 3)
    edits.gate.clear()
    chrome.eval("document.querySelectorAll('.sp-queue [data-sp=\"remove\"]')[0].click()")
    gone = _queue(chrome, lambda o: len(o["texts"]) == 2)
    edits.gate.set()
    _until(lambda: edits.calls, bool)
    chrome.wait("!window.__inflight")
    chrome.eval("document.querySelector('.sp-msg [data-sp=\"undo\"]').click()")
    back = _queue(chrome, lambda o: len(o["texts"]) == 3 and not o["undo"])
    _until(lambda: len(edits.calls) == 2, bool)
    chrome.eval("document.querySelectorAll('.sp-queue [data-sp=\"remove\"]')[1].click()")
    again = _queue(chrome, lambda o: o["undo"] and len(o["texts"]) == 2)
    chrome.wait("window.__test.waiting(5000) > 0")
    chrome.eval("window.__test.fire(5000)")
    timed = _queue(chrome, lambda o: not o["undo"])
    _until(lambda: len(edits.calls) == 3, bool)
    chrome.wait("!window.__inflight")

    row = _queue(chrome, lambda o: len(o["texts"]) == 2)
    chrome.eval("window.__test.skip(1000)")
    _touch(chrome, "touchStart", [{"x": row["songs"][1][0], "y": row["songs"][1][1]}])
    _touch(chrome, "touchEnd", [])
    _until(lambda: len(edits.calls) == 4, bool)
    chrome.wait("!window.__inflight")
    sent = _json(chrome, SENT)

    fake.queue = {"linked": True, "songs": SP_QUEUE}
    events.publish("spotify_changed")
    _queue(chrome, lambda o: len(o["texts"]) == 3)
    asked = len(fake.sent("GET", "/api/spotify/queue"))
    edits.fail["jump"] = 409
    chrome.eval("document.querySelectorAll('.sp-queue [data-sp=\"jump\"]')[0].click()")
    changed = _queue(chrome, lambda o: o["msg"] == "The queue changed. Try again.")
    refetched = _until(lambda: len(fake.sent("GET", "/api/spotify/queue")), lambda n: n > asked)
    del edits.fail["jump"]
    for name, action in (("remove", "remove"), ("jump", "jump")):
        chrome.eval("window.__test.skip(5000)")
        chrome.wait("!window.__inflight")
        edits.fail[name] = 502
        chrome.eval(f"document.querySelector('.sp-queue [data-sp=\\\"{action}\\\"]').click()")
        word = "remove" if name == "remove" else "play"
        text = f"Could not {word} the song. Try again."
        failed = _queue(chrome, lambda o, text=text: o["msg"] == text and len(o["texts"]) == 3)
        assert failed["texts"] == [_text(s) for s in SP_QUEUE] and not failed["undo"]
    assert first["msg"] is None
    assert gone["texts"] == [_text(SP_QUEUE[1]), _text(SP_QUEUE[2])]
    assert gone["msg"] == "Removed Paper Boats.Undo" and gone["undo"]
    assert back["texts"] == first["texts"]
    assert again["msg"] == "Removed Night Bus Home.Undo"
    assert timed["msg"] is None and timed["texts"] == [_text(SP_QUEUE[0]), _text(SP_QUEUE[2])]
    assert [s["url"].rsplit("/", 1)[1] for s in sent] == ["remove", "undo", "remove", "jump"]
    assert sent[0]["body"] == {"uri": "u1", "index": 0}
    assert sent[3]["body"] == {"uri": "u3", "index": 1}
    assert refetched > asked
    assert changed["texts"] == [_text(s) for s in SP_QUEUE]


TV_STILL = """(() => {
  const d = document.getElementById('channel').contentDocument;
  return [d.querySelectorAll('.tv-screen').length, d.getElementById('screen').style.transform,
    document.getElementById('control-panel').hidden];
})()"""

KIOSK_READY = """(() => {
  const f = document.getElementById('channel');
  const d = f && f.contentDocument;
  return !!(d && d.location.pathname === '/tv' && d.querySelector('.sp-queue li.sp-qrow')
    && !f.classList.contains('slide'));
})()"""


@needs_chrome
def test_handle_touch_in_the_kiosk_does_not_swipe_or_open_the_panel(chrome, server, fake, edits):  # noqa: F811
    screen = _open(chrome, server)
    chrome.send("Page.navigate", {"url": f"{server}/"})
    chrome.wait(KIOSK_READY)
    first = _queue(chrome, lambda o: len(o["texts"]) == 3, FRAME)
    grip = first["grips"][0]
    chrome.wait(
        f"document.elementFromPoint({grip[0]}, {grip[1]}) === document.getElementById('channel')"
    )
    _drag(chrome, grip, _path(grip, (grip[0] - 400, grip[1] + 10), 8))
    sideways = _queue(chrome, lambda o: o["held"], FRAME)
    swiped = chrome.eval(TV_STILL)
    _touch(chrome, "touchEnd", [])
    _queue(chrome, lambda o: not o["held"], FRAME)
    grip = first["grips"][1]
    _drag(chrome, grip, _path(grip, (grip[0] + 10, grip[1] + 40), 8))
    down = _queue(chrome, lambda o: o["held"], FRAME)
    pulled = chrome.eval(TV_STILL)
    _touch(chrome, "touchEnd", [])
    _queue(chrome, lambda o: not o["held"], FRAME)
    after = chrome.eval(TV_STILL)
    settings = _settings(server)
    assert sideways["scroll"] == 0 and down["scroll"] == 0
    assert swiped == [1, "", True] and pulled == [1, "", True] and after == [1, "", True]
    assert (settings["channel"], settings["screen_id"]) == ("screen", screen["id"])
