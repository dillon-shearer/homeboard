import io

import pytest
from fastapi.responses import JSONResponse
from PIL import Image

from app import routes_sound
from tests.chrome import api, layout_problems, needs_chrome, needs_node
from tests.test_control_panel import DOWN, OPEN, _load, _node, _sent, _swipe

KIOSK = "document.getElementById('cp-kiosk')"
SHOWN = f"!{KIOSK}.hidden"
PANEL_OPEN = "!document.getElementById('control-panel').hidden"


@needs_node
def test_preset_stepping_helpers():
    r = _node(
        """
        const I = S.INTERVAL_PRESETS, T = S.TIMEOUT_PRESETS, D = S.IDLE_PRESETS;
        console.log(JSON.stringify({
          top: S.stepPreset(I, 600, 1),
          bottom: S.stepPreset(I, 5, -1),
          up: S.stepPreset(I, 10, 1),
          down: S.stepPreset(I, 10, -1),
          snapUp: S.stepPreset(I, 12, 1),
          snap: S.nearestPreset(I, 25),
          odd: S.nearestPreset(I, 7),
          missing: S.nearestPreset(I, undefined),
          never: S.stepPreset(T, 0, -1),
          timeout: S.stepPreset(T, 5, -1),
          idleTop: S.stepPreset(D, 120, 1),
          idleBottom: S.stepPreset(D, 1, -1),
          idleSnap: S.stepPreset(D, 7, 1),
          offUp: S.stepPreset(I, 24, 1),
          offDown: S.stepPreset(I, 24, -1),
          idleOffDown: S.stepPreset(D, 9, -1),
          idleOffUp: S.stepPreset(D, 9, 1),
        }));
        """
    )
    assert r["top"] == 600
    assert r["bottom"] == 5
    assert r["up"] == 15
    assert r["down"] == 5
    assert r["snapUp"] == 15
    assert r["snap"] == 20
    assert r["odd"] == 5
    assert r["missing"] == 5
    assert r["never"] == 0
    assert r["timeout"] == 2
    assert r["idleTop"] == 120
    assert r["idleBottom"] == 1
    assert r["idleSnap"] == 10
    assert r["offUp"] == 30
    assert r["offDown"] == 20
    assert r["idleOffDown"] == 5
    assert r["idleOffUp"] == 10


@pytest.fixture
def helper(monkeypatch):
    def fake(method, path, timeout=5):
        return JSONResponse({"speaker": {"connected": False, "name": "Bar"}})

    monkeypatch.setattr(routes_sound, "helper", fake)


def _puts(chrome):
    return [s for s in _sent(chrome) if s["method"] == "PUT" and s["url"] == "/api/settings"]


@needs_chrome
def test_kiosk_settings_dialog(chrome, server, helper):
    api.put(
        f"{server}/api/settings",
        json={"interval_s": 10, "channel_timeout_min": 5, "shuffle": False},
    )
    _load(chrome, server)
    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    label = chrome.eval("document.getElementById('cp-settings').textContent")
    under_restart = chrome.eval(
        "document.getElementById('cp-restart').closest('section') === "
        "document.getElementById('cp-settings').closest('section')"
    )
    chrome.eval("document.getElementById('cp-settings').click()")
    chrome.wait(f"{SHOWN} && document.getElementById('cp-kiosk-interval_s').textContent === '10 s'")
    panel_open = chrome.eval(PANEL_OPEN)
    legends = chrome.eval(f"[...{KIOSK}.querySelectorAll('.w95-legend')].map(n => n.textContent)")
    typed = chrome.eval(f"{KIOSK}.querySelectorAll('input[type=text], input[type=number]').length")
    fit = chrome.eval(f"{KIOSK}.querySelector('input[name=cp-kiosk-fit][value=contain]').checked")
    box = chrome.eval(
        f"(d => ({{sh: d.scrollHeight, ch: d.clientHeight, top: d.getBoundingClientRect().top,"
        f" bottom: d.getBoundingClientRect().bottom}}))({KIOSK}.querySelector('.cp-dialog'))"
    )
    heights = chrome.eval(
        f"[...{KIOSK}.querySelectorAll('.cp-rocker, .w95-check, .cp-tab, #cp-kiosk-done')]"
        ".filter(n => n.offsetParent).map(n => n.getBoundingClientRect().height)"
    )

    chrome.eval(f"{KIOSK}.querySelector('[data-field=interval_s][data-step=\"1\"]').click()")
    chrome.wait("document.getElementById('cp-kiosk-interval_s').textContent === '15 s'")
    chrome.wait("window.__inflight === 0")
    chrome.eval(
        f"{KIOSK}.querySelector('[data-field=channel_timeout_min][data-step=\"-1\"]').click()"
    )
    chrome.wait("document.getElementById('cp-kiosk-channel_timeout_min').textContent === '2 min'")
    chrome.wait("window.__inflight === 0")
    chrome.eval(f"{KIOSK}.querySelector('input[data-field=shuffle]').click()")
    chrome.wait("window.__inflight === 0")
    shuffle_box = chrome.eval(f"{KIOSK}.querySelector('input[data-field=shuffle]').checked")
    puts = _puts(chrome)
    settings = api.get(f"{server}/api/settings").json()

    chrome.wait("__test.heard('settings_changed') >= 3 && window.__inflight === 0")
    chrome.eval(
        "(() => { const real = window.fetch; window.fetch = function (url, opts) {"
        " if (url !== '/api/settings' || (opts && opts.method) || window.__release)"
        " return real.apply(this, arguments);"
        " const p = real.apply(this, arguments);"
        " return new Promise(res => { window.__release = () => { res(p);"
        " return p.then(r => r.clone().json()).then(() => true); }; }); }; })()"
    )
    api.put(f"{server}/api/settings", json={"captions": True})
    chrome.wait(
        "__test.heard('settings_changed') >= 4 && !!window.__release && window.__inflight === 0"
    )
    chrome.eval(f"{KIOSK}.querySelector('input[data-field=shuffle]').click()")
    chrome.wait("window.__inflight === 0")
    chrome.run("window.__release()")
    chrome.run("new Promise(r => setTimeout(() => r(true), 0))")
    stale_shuffle = chrome.eval(f"{KIOSK}.querySelector('input[data-field=shuffle]').checked")

    chrome.eval("document.getElementById('cp-kiosk-done').click()")
    closed = chrome.eval(f"{KIOSK}.hidden")
    still_open = chrome.eval(OPEN)
    errors = chrome.eval("window.__errors")

    assert label == "Settings..."
    assert under_restart is True
    assert panel_open is True
    assert legends == ["Photos", "Collections", "Show", "Text size", "Screens", "Sound", "Night"]
    assert typed == 0
    assert fit is True
    assert box["sh"] <= box["ch"]
    assert box["top"] >= 0 and box["bottom"] <= 600
    assert round(min(heights)) >= 48
    assert [p["body"] for p in puts] == [
        {"interval_s": 15},
        {"channel_timeout_min": 2},
        {"shuffle": True},
    ]
    assert shuffle_box is True
    assert stale_shuffle is False
    assert settings["interval_s"] == 15
    assert settings["channel_timeout_min"] == 2
    assert settings["shuffle"] is True
    assert closed is True
    assert still_open is True
    assert errors == []


@needs_chrome
def test_kiosk_settings_failed_put_and_idle_close(chrome, server, helper):
    _load(chrome, server)
    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    chrome.eval("document.getElementById('cp-settings').click()")
    chrome.wait(f"{SHOWN} && document.getElementById('cp-kiosk-interval_s').textContent !== ''")
    chrome.wait(f"{COLL_ROWS}.length === 1 && window.__inflight === 0")
    for field in ("transition", "date_show", "cover_show", "fit][value=cover"):
        chrome.eval(f"{KIOSK}.querySelector('input[data-field={field}]').click()")
        chrome.wait("window.__inflight === 0")
    saved = [p["body"] for p in _puts(chrome)]
    chrome.eval(
        "(() => { const real = window.fetch; window.fetch = function (url, opts) {"
        " if (opts && opts.method === 'PATCH')"
        " return Promise.resolve(new Response('', {status: 500}));"
        " return real.apply(this, arguments); }; })()"
    )
    chrome.eval(f"{KIOSK}.querySelector('input[data-coll]').click()")
    chrome.wait(
        "!document.getElementById('cp-kiosk-error').hidden && window.__inflight === 0"
        f" && {KIOSK}.querySelector('input[data-coll]').checked"
    )
    chrome.eval("document.getElementById('cp-kiosk-error').hidden = true")
    size = "document.documentElement.style.getPropertyValue('--caption-size')"
    size_before = chrome.eval(size)
    chrome.eval(
        "(() => { const real = window.fetch; window.fetch = function (url, opts) {"
        " if (opts && opts.method === 'PUT') return Promise.resolve(new Response('', {status: 500}));"
        " return real.apply(this, arguments); }; })()"
    )
    chrome.eval(f"{KIOSK}.querySelector('input[data-field=captions]').click()")
    chrome.wait("!document.getElementById('cp-kiosk-error').hidden")
    chrome.wait("window.__inflight === 0")
    chrome.eval(f"{KIOSK}.querySelector('[data-field=caption_size][data-step=\"1\"]').click()")
    chrome.wait(f"window.__inflight === 0 && {size} === '{size_before}'")
    error = chrome.eval("document.getElementById('cp-kiosk-error').textContent")
    captions = chrome.eval(f"{KIOSK}.querySelector('input[data-field=captions]').checked")
    server_captions = api.get(f"{server}/api/settings").json()["captions"]

    chrome.eval("__test.skip(6 * 60000)")
    chrome.run("__test.tick(15000)")
    chrome.wait("document.getElementById('control-panel').hidden")

    assert [list(body) for body in saved] == [
        ["transition"],
        ["date_show"],
        ["cover_show"],
        ["fit"],
    ]
    assert error == "Could not save that setting. Try again."
    assert captions is server_captions
    assert chrome.eval(f"{KIOSK}.hidden") is True


@needs_chrome
def test_kiosk_settings_show_saved_values_like_the_phone(chrome, server, helper):
    api.put(f"{server}/api/settings", json={"interval_s": 24, "speaker_idle_minutes": 9})
    _load(chrome, server)
    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    chrome.eval(
        "(() => { const real = window.fetch; window.fetch = function (url) {"
        " if (url === '/api/settings' && !window.__failed) { window.__failed = true;"
        " return Promise.reject(new Error('down')); }"
        " return real.apply(this, arguments); }; })()"
    )
    chrome.eval("document.getElementById('cp-settings').click()")
    shown = chrome.eval(
        "['interval_s', 'speaker_idle_minutes']"
        ".map(f => document.getElementById('cp-kiosk-' + f).textContent)"
    )
    chrome.wait("!document.getElementById('cp-kiosk-error').hidden")
    load_error = chrome.eval("document.getElementById('cp-kiosk-error').textContent")
    chrome.wait("__test.waiting(2000) > 0")
    chrome.eval("__test.fire(2000)")
    chrome.wait("document.getElementById('cp-kiosk-error').hidden")
    chrome.wait("window.__inflight === 0")

    chrome.eval(f"{KIOSK}.querySelector('[data-field=interval_s][data-step=\"1\"]').click()")
    chrome.wait("window.__inflight === 0")
    chrome.eval(
        f"{KIOSK}.querySelector('[data-field=speaker_idle_minutes][data-step=\"-1\"]').click()"
    )
    chrome.wait("window.__inflight === 0")
    after = chrome.eval(
        "['interval_s', 'speaker_idle_minutes']"
        ".map(f => document.getElementById('cp-kiosk-' + f).textContent)"
    )
    settings = api.get(f"{server}/api/settings").json()

    assert shown == ["24 s", "9 min"]
    assert load_error == "Could not load the settings. Trying again."
    assert [p["body"] for p in _puts(chrome)] == [
        {"interval_s": 30},
        {"speaker_idle_minutes": 5},
    ]
    assert after == ["30 s", "5 min"]
    assert (settings["interval_s"], settings["speaker_idle_minutes"]) == (30, 5)
    assert chrome.eval("window.__errors") == []


@needs_chrome
def test_phone_idle_minutes_follow_a_board_change(chrome, server, helper):
    chrome.size(390, 844)
    chrome.send("Page.navigate", {"url": f"{server}/admin/settings"})
    chrome.wait("document.getElementById('idle-minutes').value !== ''")
    chrome.wait("window.__test && __test.heard('hello') > 0")
    api.put(f"{server}/api/settings", json={"speaker_idle_minutes": 15, "interval_s": 45})
    chrome.wait("document.getElementById('idle-minutes').value === '15'")

    assert chrome.eval("document.getElementById('interval').value") == "45"


def _photo(server, collection, color):
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), color).save(buf, "JPEG")
    r = api.post(
        f"{server}/api/photos?collection={collection}",
        files=[("files", ("p.jpg", buf.getvalue(), "image/jpeg"))],
    )
    return r.json()["created"][0]["id"]


PANE = "document.getElementById('cp-pane-photos')"
COLL_ROWS = "document.querySelectorAll('#cp-kiosk-colls li')"
LAST_ROW = f"""(() => {{
  const p = {PANE}.getBoundingClientRect(), rows = {COLL_ROWS};
  const r = rows[rows.length - 1].getBoundingClientRect();
  return {{x: p.left + p.width * 0.75, top: p.top, bottom: p.bottom,
    lastIn: r.top >= p.top - 1 && r.bottom <= p.bottom + 1, scroll: {PANE}.scrollTop}};
}})()"""


@needs_chrome
def test_kiosk_settings_tabs_collections_sizes_and_night(chrome, server, helper):
    colls = {c["name"]: c["id"] for c in api.get(f"{server}/api/collections").json()}
    for name in "ABCDEFG":
        colls[name] = api.post(f"{server}/api/collections", json={"name": name}).json()["id"]
    for name in "AB":
        api.patch(f"{server}/api/collections/{colls[name]}", json={"active": True})
    a_photo = _photo(server, colls["A"], (200, 40, 40))
    b_photo = _photo(server, colls["B"], (40, 40, 200))
    api.put(
        f"{server}/api/settings",
        json={
            "caption_size": 5,
            "clock_size": 2,
            "date_size": 12,
            "night_dim": True,
            "night_start": "22:00",
            "night_end": "08:00",
            "night_brightness": 40,
            "day_brightness": 100,
        },
    )
    _load(chrome, server)
    chrome.wait("document.getElementById('splash').hidden")
    chrome.eval(
        "(() => { const real = window.fetch; window.fetch = function (url, opts) {"
        " const p = real.apply(this, arguments);"
        " if (url === '/api/photos' && !(opts && opts.method)) p.then(r => r.clone().json())"
        ".then(l => { window.__photoIds = l.map(x => x.id); });"
        " return p; }; })()"
    )
    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    chrome.eval("document.getElementById('cp-settings').click()")
    chrome.wait(f"{SHOWN} && {COLL_ROWS}.length === 8 && window.__inflight === 0")
    tabs = chrome.eval(f"[...{KIOSK}.querySelectorAll('.cp-tab')].map(t => t.textContent)")
    first_tab = chrome.eval(f"{KIOSK}.querySelector('.cp-tab[aria-selected=true]').textContent")
    shown_rows = chrome.eval(f"[...{COLL_ROWS}].filter(li => !li.hidden).length")
    show_all = chrome.eval(f"{KIOSK}.querySelector('.show-all').textContent")

    chrome.eval(f"{KIOSK}.querySelector('input[data-coll=\"{colls['B']}\"]').click()")
    chrome.wait(
        f"window.__photoIds && !window.__photoIds.includes({b_photo}) && window.__inflight === 0"
    )
    kiosk_ids = chrome.eval("window.__photoIds")
    b_active = {c["id"]: c["active"] for c in api.get(f"{server}/api/collections").json()}[
        colls["B"]
    ]

    chrome.eval(f"{KIOSK}.querySelector('.show-all').click()")
    chrome.wait(f"[...{COLL_ROWS}].every(li => !li.hidden)")
    start = chrome.eval(LAST_ROW)
    for _ in range(10):
        o = chrome.eval(LAST_ROW)
        if o["lastIn"]:
            break
        _swipe(chrome, o["x"], list(range(int(o["bottom"]) - 20, int(o["top"]) + 20, -30)))
    end = chrome.eval(LAST_ROW)
    still_open = chrome.eval(OPEN)
    layout = {"photos": layout_problems(chrome, "#cp-kiosk")}

    chrome.eval("document.getElementById('cp-tab-text').click()")
    layout["text"] = layout_problems(chrome, "#cp-kiosk")
    text_box = chrome.eval(
        f"(d => d.scrollHeight <= d.clientHeight)({KIOSK}.querySelector('.cp-dialog'))"
    )
    chrome.eval(f"{KIOSK}.querySelector('[data-field=caption_size][data-step=\"1\"]').click()")
    caption_var = chrome.eval("document.documentElement.style.getPropertyValue('--caption-size')")
    chrome.wait("window.__inflight === 0")
    chrome.eval(f"{KIOSK}.querySelector('[data-field=clock_size][data-step=\"-1\"]').click()")
    chrome.eval(f"{KIOSK}.querySelector('[data-field=date_size][data-step=\"1\"]').click()")
    chrome.wait("window.__inflight === 0")
    sizes = chrome.eval(
        "['clock_size', 'date_size', 'caption_size']"
        ".map(f => document.getElementById('cp-kiosk-' + f).textContent)"
    )

    chrome.eval("document.getElementById('cp-tab-board').click()")
    layout["board"] = layout_problems(chrome, "#cp-kiosk")
    note = chrome.eval("document.getElementById('cp-kiosk-night-note').textContent")
    chrome.eval(f"{KIOSK}.querySelector('input[data-field=night_dim]').click()")
    chrome.wait("window.__inflight === 0")
    settings = api.get(f"{server}/api/settings").json()

    chrome.eval("document.getElementById('cp-kiosk-done').click()")
    chrome.eval("document.getElementById('cp-settings').click()")
    reopened = chrome.eval(f"{KIOSK}.querySelector('.cp-tab[aria-selected=true]').textContent")

    assert tabs == ["Photos", "Text", "Board"]
    assert first_tab == "Photos" and reopened == "Photos"
    assert shown_rows == 5
    assert show_all == "Show all (8)"
    assert {
        "method": "PATCH",
        "url": f"/api/collections/{colls['B']}",
        "body": {"active": False},
    } in _sent(chrome)
    assert b_active is False
    assert a_photo in kiosk_ids and b_photo not in kiosk_ids
    assert start["lastIn"] is False
    assert end["lastIn"] is True and end["scroll"] > 0
    assert still_open is True
    assert layout == {"photos": [], "text": [], "board": []}, layout
    assert text_box is True
    assert caption_var == "6vh"
    assert sizes == ["3", "12", "6"]
    assert note.startswith("40% from 10:00 PM, 100% from 8:00 AM")
    assert [p["body"] for p in _puts(chrome)] == [
        {"caption_size": 6},
        {"clock_size": 3},
        {"night_dim": False},
    ]
    assert settings["caption_size"] == 6 and settings["night_dim"] is False
    assert chrome.eval("window.__errors") == []
