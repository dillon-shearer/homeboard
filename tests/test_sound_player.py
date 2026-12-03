import json

from app import events
from tests.chrome import api, needs_chrome
from tests.test_tv_screen import SP_QUEUE, SP_SHOWN, _json, _sp_until, _touch, _until, fake
from tests.test_tv_spotify import _playing
from tests.test_tv_spotify_queue_edit import _path, edits

__all__ = ["edits", "fake"]

FRESH = ("GET", "/api/spotify/now?fresh=1")

PLAYER = """JSON.stringify((() => {
  const q = s => document.querySelector(s);
  const t = s => q(s) ? q(s).textContent : null;
  return {
    track: t('.player-track'), artist: t('.player-artist'),
    cover: q('.player-cover img') ? q('.player-cover img').src : null,
    toggle: t('[data-sp="toggle"]'), vol: t('.volume-value'),
    sp: document.querySelectorAll('[data-sp]').length,
    tiles: [...document.querySelectorAll('[data-playlist]')].map(b => b.getAttribute('data-playlist')),
  };
})())"""


def _player(chrome):
    return json.loads(chrome.eval(PLAYER))


def _open(chrome, server, width=390):
    chrome.size(width, 844)
    chrome.send("Page.navigate", {"url": f"{server}/admin/sound"})
    chrome.wait("__test.heard('hello') > 0")


def _playing_page(chrome, server, fake, **over):
    fake.now = _playing(**over)
    _open(chrome, server)
    chrome.wait("document.querySelector('.player-track')?.textContent === 'Here Comes the Sun'")


@needs_chrome
def test_not_linked_shows_settings_link_and_no_controls(chrome, server, fake):
    fake.now = {"linked": False, "reason": "not linked"}
    _open(chrome, server)
    chrome.wait("!document.getElementById('not-linked').hidden")
    link = chrome.eval("document.querySelector('#not-linked a').getAttribute('href')")
    assert link == "/admin/settings"
    assert _player(chrome)["sp"] == 0
    assert chrome.eval("document.getElementById('speaker-group').hidden")
    assert chrome.eval("document.getElementById('playlists-group').hidden")
    assert chrome.eval("document.getElementById('queue-group').hidden")
    assert chrome.eval("document.querySelectorAll('#queue li').length") == 0
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_playing_shows_track_cover_and_pause(chrome, server, fake):
    _playing_page(chrome, server, fake)
    out = _player(chrome)
    assert out["track"] == "Here Comes the Sun" and out["artist"] == "The Beatles"
    assert out["cover"] == fake.now["cover"]
    assert out["toggle"] == "Pause" and out["vol"] == "40%"
    assert chrome.eval("document.querySelector('[data-sp=\"here\"]').parentNode.hidden")
    small = chrome.eval(
        "[...document.querySelectorAll('.player-transport [data-sp]')]"
        ".filter(b => b.offsetParent && b.getBoundingClientRect().height < 48).length"
    )
    assert small == 0
    chrome.eval("document.querySelector('[data-sp=\"toggle\"]').click()")
    assert _player(chrome)["toggle"] == "Play"
    _sp_until(lambda: fake.sent("POST", "/api/spotify/pause"), "the pause call")
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_play_here_when_playing_elsewhere(chrome, server, fake):
    _playing_page(chrome, server, fake, on_board=False, device="Phone")
    chrome.wait("!document.querySelector('[data-sp=\"here\"]').parentNode.hidden")
    chrome.eval("document.querySelector('[data-sp=\"here\"]').click()")
    _sp_until(lambda: fake.sent("POST", "/api/spotify/play-here"), "the play here call")
    assert not fake.sent("POST", "/api/spotify/play")


@needs_chrome
def test_next_posts_next(chrome, server, fake):
    _playing_page(chrome, server, fake)
    chrome.eval("document.querySelector('[data-sp=\"next\"]').click()")
    _sp_until(lambda: fake.sent("POST", "/api/spotify/next"), "the next call")
    sent = json.loads(chrome.eval("JSON.stringify(window.__sent)"))
    assert [c["url"] for c in sent] == ["/api/spotify/next"]


@needs_chrome
def test_volume_up_puts_from_the_just_loaded_volume(chrome, server, fake):
    _playing_page(chrome, server, fake, volume=50)
    chrome.eval("document.querySelector('[data-sp=\"vol-up\"]').click()")
    _sp_until(lambda: fake.sent("PUT", "/api/spotify/volume"), "the volume call")
    put = fake.sent("PUT", "/api/spotify/volume")[0]
    assert put[2] == {"volume_percent": 52}
    assert FRESH not in fake.calls
    sent = json.loads(chrome.eval("JSON.stringify(window.__sent)"))
    assert sent == [{"method": "PUT", "url": "/api/spotify/volume", "body": {"percent": 52}}]
    assert _player(chrome)["vol"] == "52%"


@needs_chrome
def test_unknown_volume_disables_controls(chrome, server, fake):
    _playing_page(chrome, server, fake, volume=None)
    assert _player(chrome)["vol"] == "--%"
    disabled = chrome.eval(
        "[...document.querySelectorAll('.player-volume button, .player-volume input')]"
        ".every(b => b.disabled)"
    )
    assert disabled is True


@needs_chrome
def test_playlist_tile_plays_it(chrome, server, fake):
    api.put(f"{server}/api/spotify/shown", json=SP_SHOWN).raise_for_status()
    _playing_page(chrome, server, fake)
    chrome.wait(f"document.querySelectorAll('[data-playlist]').length === {len(SP_SHOWN)}")
    assert _player(chrome)["tiles"] == [p["id"] for p in SP_SHOWN]
    assert chrome.eval("document.getElementById('playlists-none').hidden")
    chrome.eval("document.querySelector('[data-playlist=\"pl-dinner\"]').click()")
    _sp_until(lambda: fake.sent("POST", "/api/spotify/play-playlist"), "the playlist call")
    assert fake.sent("POST", "/api/spotify/play-playlist") == [
        ("POST", "/api/spotify/play-playlist", "pl-dinner")
    ]
    more = SP_SHOWN + [{"id": f"x{n}", "name": f"X {n}", "cover": None} for n in range(6)]
    api.put(f"{server}/api/spotify/shown", json=more).raise_for_status()
    _open(chrome, server)
    chrome.wait(f"document.querySelectorAll('[data-playlist]').length === {len(more)}")
    seen = "[...document.querySelectorAll('[data-playlist]')].filter(b => b.offsetParent).length"
    assert chrome.eval(seen) == 5
    button = "document.querySelector('#board-playlists + .show-all')"
    assert chrome.eval(f"{button}.textContent") == f"Show all ({len(more)})"
    chrome.eval(f"{button}.click()")
    assert chrome.eval(seen) == len(more)


@needs_chrome
def test_no_shown_playlists_points_to_settings(chrome, server, fake):
    _playing_page(chrome, server, fake)
    chrome.wait("!document.getElementById('playlists-none').hidden")
    link = chrome.eval("document.querySelector('#playlists-none a').getAttribute('href')")
    assert link == "/admin/settings"


@needs_chrome
def test_spotify_changed_updates_title_and_cover(chrome, server, fake):
    _playing_page(chrome, server, fake)
    chrome.eval("window.__marker = 1")
    fake.now = _playing(track="Something", cover=SP_SHOWN[0]["cover"])
    events.publish("spotify_changed")
    chrome.wait("document.querySelector('.player-track').textContent === 'Something'")
    assert _player(chrome)["cover"] == SP_SHOWN[0]["cover"]
    assert chrome.eval("window.__marker") == 1


@needs_chrome
def test_fits_a_360px_phone(chrome, server, fake):
    api.put(f"{server}/api/spotify/shown", json=SP_SHOWN).raise_for_status()
    fake.now = _playing()
    _open(chrome, server, 360)
    chrome.wait("document.querySelectorAll('[data-playlist]').length > 0")
    assert chrome.eval("document.scrollingElement.scrollWidth") <= 360
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_shuffle_repeat_and_seek(chrome, server, fake):
    _playing_page(chrome, server, fake, duration_ms=200000, shuffle=True, repeat="one")
    press = "(b => { b.click(); return [b.textContent, b.classList.contains('on')]; })(%s)"
    shuffle = "document.querySelector('[data-sp=\"shuffle\"]')"
    repeat = "document.querySelector('[data-sp=\"repeat\"]')"
    chrome.wait(f"{shuffle}.classList.contains('on') && {repeat}.textContent === 'Repeat one'")
    assert chrome.eval(press % shuffle) == ["Shuffle", False]
    assert chrome.eval(press % repeat) == ["Repeat", False]
    chrome.eval(
        "(s => { s.value = '500'; s.dispatchEvent(new Event('input', {bubbles: true}));"
        " s.dispatchEvent(new Event('change', {bubbles: true})); })"
        "(document.querySelector('.player-seek'))"
    )
    _sp_until(lambda: fake.sent("PUT", "/api/spotify/seek"), "the seek call")
    chrome.wait("window.__inflight === 0")
    sent = json.loads(chrome.eval("JSON.stringify(window.__sent)"))
    assert sent == [
        {"method": "PUT", "url": "/api/spotify/shuffle", "body": {"on": False}},
        {"method": "PUT", "url": "/api/spotify/repeat", "body": {"mode": "off"}},
        {"method": "PUT", "url": "/api/spotify/seek", "body": {"ms": 100000}},
    ]
    elapsed = chrome.eval("document.querySelectorAll('.player-time')[0].textContent")
    assert elapsed in ("1:40", "1:41")
    assert chrome.eval("window.__errors") == []


LONG = "A" * 76 + " end"

QUEUE = """JSON.stringify((() => {
  const rows = [...document.querySelectorAll('#queue li.sp-qrow')];
  const box = n => { const b = n.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2, b.width, b.height]; };
  const name = rows.length ? rows[rows.length - 1].querySelector('.sp-name') : null;
  const order = ['player', 'queue-group', 'board-playlists'].map(id => document.getElementById(id))
    .map(n => n.getBoundingClientRect().top);
  return {texts: rows.map(r => r.textContent), none: document.querySelector('#queue li.none')?.textContent || null,
    grips: rows.map(r => box(r.querySelector('.sp-grip'))), xs: rows.map(r => box(r.querySelector('.sp-qx'))),
    thumbs: rows.filter(r => r.querySelector('.queue-thumb')).length,
    held: !!document.querySelector('#queue .held'), scroll: document.scrollingElement.scrollTop,
    wide: document.scrollingElement.scrollWidth,
    cut: name ? [name.scrollWidth > name.clientWidth, getComputedStyle(name).textOverflow,
      name.getBoundingClientRect().height < 2 * parseFloat(getComputedStyle(name).fontSize)] : null,
    order: order, note: document.getElementById('queue-note').hidden ? null : document.getElementById('queue-note').textContent,
    undo: document.getElementById('queue-undo').hidden ? null : document.getElementById('queue-undo-text').textContent};
})())"""

SENT_QUEUE = "JSON.stringify(window.__sent.filter(s => s.url.indexOf('/api/spotify/queue/') === 0))"


def _queue(chrome, ready):
    out = _until(lambda: _json(chrome, QUEUE), lambda o: o and ready(o))
    assert out and ready(out), out
    return out


def _qtext(song):
    return f"{song['title']} - {song['artist']}"


def _queue_page(chrome, server, fake, width=390, **over):
    api.put(f"{server}/api/spotify/shown", json=SP_SHOWN).raise_for_status()
    fake.now = _playing(**over)
    fake.queue = {
        "linked": True,
        "songs": SP_QUEUE + [{"uri": "u4", "title": LONG, "artist": "Zed", "cover": None}],
    }
    chrome.size(width, 568)
    chrome.touch(True)
    chrome.send("Page.navigate", {"url": f"{server}/admin/sound"})
    chrome.wait("__test.heard('hello') > 0")
    chrome.wait("document.querySelectorAll('[data-playlist]').length > 0")
    return _queue(chrome, lambda o: len(o["texts"]) == 4)


def _grip_drag(chrome, start, end):
    _touch(chrome, "touchStart", [{"x": start[0], "y": start[1]}])
    for x, y in _path(start, end):
        _touch(chrome, "touchMove", [{"x": x, "y": y}])


@needs_chrome
def test_queue_rows_fit_320px_and_a_handle_drag_moves_a_song(chrome, server, fake, edits):
    first = _queue_page(chrome, server, fake, 320)
    chrome.eval("document.getElementById('queue-group').scrollIntoView()")
    first = _queue(chrome, lambda o: o["scroll"] > 0)
    grip, top = first["grips"][2], first["grips"][0]
    edits.gate.clear()
    _grip_drag(chrome, grip, (grip[0], top[1] - 20))
    during = _queue(chrome, lambda o: o["held"])
    _touch(chrome, "touchEnd", [])
    moved = _queue(chrome, lambda o: not o["held"] and o["texts"][0] == _qtext(SP_QUEUE[2]))
    edits.gate.set()
    chrome.wait("!window.__inflight")
    sent = _json(chrome, SENT_QUEUE)

    edits.fail["move"] = 502
    grip, top = moved["grips"][2], moved["grips"][0]
    _grip_drag(chrome, grip, (grip[0], top[1] - 20))
    _touch(chrome, "touchEnd", [])
    failed = _queue(chrome, lambda o: o["note"] == "Could not move the song. Try again.")
    assert first["order"][0] < first["order"][1] < first["order"][2]
    assert first["thumbs"] == 4 and first["texts"][3] == f"{LONG} - Zed"
    assert first["wide"] <= 320
    assert all(g[2] >= 44 and g[3] >= 44 for g in first["grips"] + first["xs"])
    assert first["cut"] == [True, "ellipsis", True]
    assert during["scroll"] == first["scroll"] and moved["scroll"] == first["scroll"]
    assert moved["texts"][:3] == [_qtext(SP_QUEUE[i]) for i in (2, 0, 1)]
    assert sent == [
        {
            "method": "POST",
            "url": "/api/spotify/queue/move",
            "body": {"uri": "u3", "from": 2, "to": 0},
        }
    ]
    assert failed["texts"] == moved["texts"]
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_queue_x_removes_with_undo_a_tap_jumps_and_a_409_refetches(chrome, server, fake, edits):
    first = _queue_page(chrome, server, fake)
    chrome.eval("document.querySelectorAll('#queue .sp-qx')[0].click()")
    gone = _queue(chrome, lambda o: len(o["texts"]) == 3 and o["undo"])
    _until(lambda: edits.calls, bool)
    chrome.wait("!window.__inflight")
    chrome.eval("document.getElementById('queue-undo-btn').click()")
    back = _queue(chrome, lambda o: len(o["texts"]) == 4 and not o["undo"])
    _until(lambda: len(edits.calls) == 2, bool)
    chrome.wait("!window.__inflight")
    chrome.eval("document.querySelectorAll('#queue .sp-qsong')[1].click()")
    jumped = _queue(chrome, lambda o: len(o["texts"]) == 2)
    _until(lambda: len(edits.calls) == 3, bool)
    chrome.wait("!window.__inflight")
    sent = _json(chrome, SENT_QUEUE)

    asked = len(fake.sent("GET", "/api/spotify/queue"))
    edits.fail["jump"] = 409
    chrome.eval("document.querySelectorAll('#queue .sp-qsong')[0].click()")
    changed = _queue(chrome, lambda o: o["note"] == "The queue changed. Try again.")
    refetched = _until(lambda: len(fake.sent("GET", "/api/spotify/queue")), lambda n: n > asked)
    assert gone["undo"] == "Removed Paper Boats." and gone["texts"][0] == _qtext(SP_QUEUE[1])
    assert back["texts"] == first["texts"]
    assert jumped["texts"] == first["texts"][2:]
    assert [s["url"].rsplit("/", 1)[1] for s in sent] == ["remove", "undo", "jump"]
    assert sent[0]["body"] == {"uri": "u1", "index": 0} and sent[2]["body"] == {
        "uri": "u2",
        "index": 1,
    }
    assert changed["texts"] == jumped["texts"] and refetched > asked
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_queue_empty_and_needs_signin(chrome, server, fake):
    fake.now = _playing()
    fake.queue = {"linked": True, "songs": []}
    _open(chrome, server)
    empty = _queue(chrome, lambda o: o["none"] and o["none"] != "Loading...")
    fake.queue = {"linked": True, "needs_signin": True, "songs": []}
    events.publish("spotify_changed")
    chrome.wait("!document.getElementById('queue-signin').hidden")
    signin = chrome.eval("document.getElementById('queue-signin').textContent")
    link = chrome.eval("document.querySelector('#queue-signin a').getAttribute('href')")
    assert empty["none"] == "Nothing in the queue. Pick a playlist."
    assert signin.startswith("Sign in to Spotify again to show the queue.")
    assert link == "/admin/settings"
    assert chrome.eval("document.querySelectorAll('#queue li').length") == 0


TAPPED = """JSON.stringify({track: document.querySelector('.player-track').textContent,
  status: document.querySelector('.player-status').hidden ? null : document.querySelector('.player-status').textContent,
  note: document.getElementById('player-note').hidden ? null : document.getElementById('player-note').textContent,
  down: [...document.querySelectorAll('.down')].map(b => b.getAttribute('data-sp') || b.getAttribute('data-playlist')),
  queue: [...document.querySelectorAll('#queue li.sp-qrow')].map(r => r.textContent)})"""


@needs_chrome
def test_taps_show_at_once_go_back_on_failure_and_hold_a_lagging_reply(chrome, server, fake):
    first = _queue_page(chrome, server, fake, on_board=False, device="Phone")
    gate = fake.gate

    def tapped(ready):
        out = _until(lambda: _json(chrome, TAPPED), lambda o: o and ready(o))
        assert out and ready(out), out
        return out

    def held(selector, ready):
        chrome.wait("window.__inflight === 0")
        gate.clear()
        chrome.eval(f"document.querySelector('{selector}').click()")
        return tapped(ready)

    chrome.wait("window.__inflight === 0")
    fake.fail["next"] = 502
    instant = held('[data-sp="next"]', lambda o: o["track"] == SP_QUEUE[0]["title"])
    gate.set()
    failed = tapped(lambda o: o["note"] == "Could not reach Spotify")
    chrome.wait("window.__inflight === 0")
    del fake.fail["next"]

    skipped = held('[data-sp="next"]', lambda o: o["track"] == SP_QUEUE[0]["title"])
    polled = len(fake.sent("GET", "/api/spotify/now"))
    events.publish("spotify_changed")
    _until(lambda: len(fake.sent("GET", "/api/spotify/now")), lambda n: n > polled)
    chrome.wait("window.__inflight <= 1")
    lagging = tapped(lambda o: True)
    gate.set()

    back = held('[data-sp="previous"]', lambda o: o["status"] == "Starting...")
    gate.set()
    here = held('[data-sp="here"]', lambda o: o["status"] == "Starting...")
    gate.set()
    playlist = held('[data-playlist="pl-dinner"]', lambda o: o["status"] == "Starting...")
    gate.set()
    chrome.wait("window.__inflight === 0")

    assert instant["queue"] == first["texts"][1:] and instant["down"] == []
    assert failed["track"] == "Here Comes the Sun" and failed["queue"] == first["texts"]
    assert skipped["queue"] == first["texts"][1:]
    assert lagging["track"] == SP_QUEUE[0]["title"]
    assert back["down"] == ["previous"]
    assert here["down"] == ["here"]
    assert playlist["down"] == ["pl-dinner"]
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_queue_song_tap_shows_that_song_before_the_reply(chrome, server, fake, edits):
    first = _queue_page(chrome, server, fake)
    chrome.wait("window.__inflight === 0")
    edits.gate.clear()
    chrome.eval("document.querySelectorAll('#queue .sp-qsong')[1].click()")
    out = _until(lambda: _json(chrome, TAPPED), lambda o: o and o["track"] == SP_QUEUE[1]["title"])
    edits.gate.set()
    chrome.wait("window.__inflight === 0")

    assert out["track"] == SP_QUEUE[1]["title"]
    assert out["queue"] == first["texts"][2:]
    assert chrome.eval("window.__errors") == []
