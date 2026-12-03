import io
import json
import subprocess
import time

import pytest
from fastapi.responses import JSONResponse
from PIL import Image

from app import routes_sound, spotify
from tests.chrome import api, layout_problems, needs_chrome, needs_node
from tests.test_caption_lifetime import DISPLAY_JS


def _node(body):
    script = f"const S = require({json.dumps(str(DISPLAY_JS))});\n{body}"
    out = subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(out.stdout)


@needs_node
def test_panel_drag_helpers():
    r = _node(
        """
        const h = 600;
        console.log(JSON.stringify({
          down: S.panelCommits(0, S.SWIPE_PX + 1, 0),
          short: S.panelCommits(0, S.SWIPE_PX, 0),
          fling: S.panelCommits(0, 40, 1),
          left: S.panelCommits(0, S.SWIPE_PX + 40, 0),
          sideways: S.panelCommits(200, S.SWIPE_PX + 40, 0),
          up: S.panelCommits(0, -200, 0),
          offsets: [
            S.panelOffset(0, h, false), S.panelOffset(200, h, false), S.panelOffset(900, h, false),
            S.panelOffset(-50, h, false), S.panelOffset(0, h, true), S.panelOffset(-200, h, true),
            S.panelOffset(150, h, true), S.panelOffset(-900, h, true),
          ],
        }));
        """
    )
    assert r["down"] is True
    assert r["short"] is False
    assert r["fling"] is True
    assert r["left"] is True
    assert r["sideways"] is False
    assert r["up"] is False
    assert r["offsets"] == [-600, -400, 0, -600, 0, -200, 0, -600]


class FakeHelper:
    def __init__(self):
        self.connected = False
        self.calls = []

    def __call__(self, method, path, timeout=5):
        self.calls.append((method, path))
        if path == "/connect":
            self.connected = True
        elif path == "/disconnect":
            self.connected = False
        if path == "/status":
            return JSONResponse({"speaker": {"connected": self.connected, "name": "Bar"}})
        return JSONResponse({"ok": True})


@pytest.fixture
def helper(monkeypatch):
    fake = FakeHelper()
    monkeypatch.setattr(routes_sound, "helper", fake)
    return fake


_clock = [0.0]


def _touch(chrome, kind, points):
    step = {"touchStart": 1, "touchEnd": 0.1}.get(kind, 0.02)
    _clock[0] = max(_clock[0] + step, time.time())
    chrome.send(
        "Input.dispatchTouchEvent", {"type": kind, "touchPoints": points, "timestamp": _clock[0]}
    )


def _swipe(chrome, x, ys):
    _touch(chrome, "touchStart", [{"x": x, "y": ys[0]}])
    for y in ys[1:]:
        _touch(chrome, "touchMove", [{"x": x, "y": y}])
        time.sleep(0.02)
    _touch(chrome, "touchEnd", [])


def _sent(chrome):
    return json.loads(chrome.eval("JSON.stringify(window.__sent)"))


OPEN = (
    "!document.getElementById('control-panel').hidden && "
    "document.getElementById('control-panel').style.transform === 'translateY(0px)' && "
    "!document.getElementById('control-panel').classList.contains('slide')"
)
HIDDEN = "document.getElementById('control-panel').hidden"
DOWN = list(range(80, 460, 40))


def _load(chrome, server):
    chrome.size(1024, 600)
    chrome.touch(True)
    chrome.send("Page.navigate", {"url": f"{server}/"})
    chrome.wait("window.__test && __test.heard('hello') > 0 && window.__inflight === 0")


MUSIC = {
    "linked": True,
    "playing": True,
    "on_board": False,
    "track": "Bohemian Rhapsody - Remastered 2011 Edition With A Very Long Title",
    "artist": "Queen",
    "volume": 45,
    "device": "Kitchen phone",
}
FORCED = [
    "#control-panel .cp-screens { margin-bottom: -120px; }",
    "#control-panel .cp-photos { margin-top: -50px; }",
]


@needs_chrome
def test_control_panel_screens_speaker_and_brightness(chrome, server, helper, monkeypatch):
    monkeypatch.setattr(spotify, "now_playing", lambda data_dir, fresh=False: MUSIC)
    extra = api.post(f"{server}/api/screens", json={"name": "Kitchen"}).json()
    for n in range(8 - len(api.get(f"{server}/api/screens").json())):
        api.post(f"{server}/api/screens", json={"name": f"Room {n}"})
    names = [s["name"] for s in api.get(f"{server}/api/screens").json()]
    _load(chrome, server)
    _swipe(chrome, 500, [300, 310, 330, 340])
    time.sleep(0.4)
    sideways_hidden = chrome.eval(HIDDEN)

    _touch(chrome, "touchStart", [{"x": 500, "y": 80}])
    for y in range(120, 400, 40):
        _touch(chrome, "touchMove", [{"x": 500, "y": y}])
        time.sleep(0.02)
    half_shade = float(chrome.eval("getComputedStyle(document.getElementById('cp-shade')).opacity"))
    _touch(chrome, "touchEnd", [])
    chrome.wait(OPEN)
    chrome.wait("getComputedStyle(document.getElementById('cp-shade')).opacity === '0.6'")
    chrome.wait(
        "!document.getElementById('cp-now').hidden && "
        "!document.getElementById('cp-now-here').hidden && "
        "!document.getElementById('cp-photos').hidden"
    )
    chrome.eval(
        "(n => { n.textContent = 'Hidden. Turn it back on from the phone Photos page.';"
        " n.hidden = false; })(document.getElementById('cp-photo-note'))"
    )
    worst = layout_problems(chrome, "#control-panel")
    forced = []
    for style in FORCED:
        chrome.eval(
            "(s => { s.id = 'forced'; s.textContent = " + json.dumps(style) + ";"
            " document.head.appendChild(s); })(document.createElement('style'))"
        )
        forced.append(layout_problems(chrome, "#control-panel"))
        chrome.eval("document.getElementById('forced').remove()")
    chrome.eval("document.getElementById('cp-photo-note').hidden = true")
    chrome.eval(
        "(n => { n.textContent = 'Could not save the brightness. Try again.';"
        " n.hidden = false; })(document.getElementById('cp-brightness-error'))"
    )
    chrome.eval(
        "document.getElementById('cp-speaker-state').textContent ="
        " 'Could not disconnect the speaker. Try again.'"
    )
    unforced = layout_problems(chrome, "#control-panel")
    chrome.eval("document.getElementById('cp-brightness-error').hidden = true")
    shade = chrome.eval(
        "(() => { const s = document.getElementById('cp-shade'), r = s.getBoundingClientRect(),"
        " p = document.getElementById('control-panel').getBoundingClientRect();"
        " return {hidden: s.hidden, opacity: getComputedStyle(s).opacity,"
        " box: [r.left, r.top, r.right, r.bottom], top: p.top, left: p.left,"
        " right: innerWidth - p.right, bottom: innerHeight - p.bottom,"
        " vw: innerWidth, vh: innerHeight}; })()"
    )
    labels = chrome.eval(
        "[...document.querySelectorAll('#cp-screens .cp-icon')].map(b => b.textContent)"
    )
    title = chrome.eval("document.getElementById('cp-title').textContent")

    strip = chrome.eval(
        "(r => ({y: r.top + r.height / 2, left: r.left, right: r.right}))"
        "(document.getElementById('cp-screens').getBoundingClientRect())"
    )
    _touch(chrome, "touchStart", [{"x": strip["right"] - 60, "y": strip["y"]}])
    for x in range(int(strip["right"]) - 100, int(strip["left"]) + 100, -40):
        _touch(chrome, "touchMove", [{"x": x, "y": strip["y"]}])
        time.sleep(0.02)
    _touch(chrome, "touchEnd", [])
    chrome.wait("document.getElementById('cp-screens').scrollLeft > 0")
    time.sleep(0.4)
    strip_open = chrome.eval(OPEN)
    strip_channel = api.get(f"{server}/api/settings").json()["channel"]
    strip_sent = [s for s in _sent(chrome) if "channel" in (s.get("body") or {})]

    chrome.wait("document.getElementById('cp-speaker-state').textContent === 'Off'")
    chrome.eval("document.getElementById('cp-speaker').click()")
    chrome.wait("document.getElementById('cp-speaker-state').textContent === 'Connected'")
    checked = chrome.eval("document.getElementById('cp-speaker').getAttribute('aria-checked')")
    chrome.eval("document.getElementById('cp-speaker').click()")
    chrome.wait("document.getElementById('cp-speaker-state').textContent === 'Off'")
    speaker_posts = [c for c in helper.calls if c[0] == "POST"]

    chrome.eval(
        "(s => { s.value = '40'; s.dispatchEvent(new Event('input')); })"
        "(document.getElementById('cp-brightness'))"
    )
    dim_live = chrome.eval("document.getElementById('dim').style.opacity")
    readout = chrome.eval("document.getElementById('cp-brightness-value').textContent")
    chrome.eval("document.getElementById('cp-brightness').dispatchEvent(new Event('change'))")
    chrome.wait("window.__inflight === 0 && window.__sent.length > 0")
    brightness = api.get(f"{server}/api/settings").json()["brightness"]
    chrome.eval(
        "(f => { window.fetch = (u, o) => String(u) === '/api/sound/connect' ||"
        " (o && o.method === 'PUT' && String(o.body).indexOf('brightness') !== -1)"
        " ? Promise.resolve(new Response('{}', {status: 500})) : f(u, o); })(window.fetch)"
    )
    chrome.eval(
        "(s => { s.value = '70'; s.dispatchEvent(new Event('input'));"
        " s.dispatchEvent(new Event('change')); })(document.getElementById('cp-brightness'))"
    )
    bright_error = chrome.wait(
        "(n => !n.hidden && n.textContent)(document.getElementById('cp-brightness-error'))"
    )
    chrome.wait("document.getElementById('cp-brightness').value === '40'")
    chrome.eval("document.getElementById('cp-speaker').click()")
    speaker_error = chrome.wait(
        "(t => t.indexOf('Could not') === 0 && t)"
        "(document.getElementById('cp-speaker-state').textContent)"
    )

    box = chrome.eval(
        "(() => { const b = [...document.querySelectorAll('#cp-screens .cp-icon')]"
        ".find(n => n.textContent === 'Kitchen').getBoundingClientRect();"
        " return {x: b.left + b.width / 2, y: b.top + b.height / 2}; })()"
    )
    _touch(chrome, "touchStart", [box])
    _touch(chrome, "touchEnd", [])
    chrome.wait(HIDDEN)
    chrome.wait("window.__inflight === 0")
    sent = _sent(chrome)
    settings = api.get(f"{server}/api/settings").json()
    errors = chrome.eval("window.__errors")

    assert worst == [], "; ".join(worst)
    assert any(p.endswith("overlaps cp-screens") for p in forced[0]), forced[0]
    assert any("cp-photos" in p and "overlaps" in p for p in forced[1]), forced[1]
    assert unforced == [], unforced
    assert sideways_hidden is True
    assert strip_open is True and strip_channel == "photos" and strip_sent == []
    assert 0.2 <= half_shade <= 0.4
    assert shade["hidden"] is False and shade["opacity"] == "0.6"
    assert shade["box"] == [0, 0, shade["vw"], shade["vh"]]
    assert shade["top"] >= 0.05 * shade["vh"] - 0.5 and shade["bottom"] >= 0.05 * shade["vh"] - 0.5
    assert shade["left"] >= 0.04 * shade["vw"] - 0.5 and shade["right"] >= 0.04 * shade["vw"] - 0.5
    assert title == "Control Panel"
    assert labels == ["Photos"] + names
    assert "Kitchen" in names
    assert checked == "true"
    assert speaker_posts == [("POST", "/connect"), ("POST", "/disconnect")]
    assert float(dim_live) == pytest.approx(0.6)
    assert readout == "40%"
    assert brightness == 40
    assert bright_error == "Could not save the brightness. Try again."
    assert speaker_error == "Could not connect the speaker. Try again."
    assert {"method": "PUT", "url": "/api/settings", "body": {"brightness": 40}} in sent
    assert sent[-1] == {
        "method": "PUT",
        "url": "/api/settings",
        "body": {"channel": "screen", "screen_id": extra["id"]},
    }
    assert settings["channel"] == "screen" and settings["screen_id"] == extra["id"]
    assert chrome.eval("document.getElementById('channel').style.transform") == "translateX(0px)"
    assert errors == []


@needs_chrome
def test_control_panel_restart_and_idle_close(chrome, server, helper):
    _load(chrome, server)
    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    chrome.eval("document.getElementById('cp-restart').click()")
    asked = chrome.eval("!document.getElementById('cp-confirm').hidden")
    text = chrome.eval("document.getElementById('cp-confirm-text').textContent")
    buttons = chrome.eval(
        "[...document.querySelectorAll('#cp-confirm button')].map(b => b.textContent)"
    )
    chrome.eval("document.getElementById('cp-restart-no').click()")
    cancelled = chrome.eval("document.getElementById('cp-confirm').hidden")
    time.sleep(0.2)
    after_cancel = list(helper.calls)

    chrome.eval("__test.skip(6 * 60000)")
    chrome.run("__test.tick(15000)")
    chrome.wait(HIDDEN)

    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    gap = {"x": 15, "y": 300}
    _touch(chrome, "touchStart", [gap])
    _touch(chrome, "touchEnd", [])
    chrome.wait(HIDDEN)
    shade_hidden = chrome.eval("document.getElementById('cp-shade').hidden")
    chrome.eval(
        "window.__under = null; document.addEventListener('touchstart',"
        " e => { window.__under = e.target.id || e.target.tagName; }, {once: true})"
    )
    _touch(chrome, "touchStart", [gap])
    _touch(chrome, "touchEnd", [])
    chrome.wait("window.__under !== null")
    under = chrome.eval("window.__under")

    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    chrome.eval("document.getElementById('cp-restart').click()")
    chrome.eval(
        "document.getElementById('cp-restart-yes').click();"
        "document.getElementById('cp-restart-yes').click()"
    )
    chrome.wait("!document.getElementById('splash').hidden")
    chrome.wait("window.__inflight === 0")
    label = chrome.eval("document.querySelector('#splash #label').textContent")
    reboots = [s for s in _sent(chrome) if s["url"] == "/api/sound/reboot"]
    errors = chrome.eval("window.__errors")

    assert asked is True
    assert text == "Restart the board? It takes about a minute."
    assert buttons == ["Restart", "Cancel"]
    assert cancelled is True
    assert shade_hidden is True
    assert under != "cp-shade"
    assert ("POST", "/reboot") not in after_cancel
    assert len(reboots) == 1 and reboots[0]["method"] == "POST"
    assert helper.calls.count(("POST", "/reboot")) == 1
    assert label == "Home Board is restarting..."
    assert chrome.eval("document.getElementById('splash').classList.contains('fade')") is False
    assert errors == []


FRONT = "(document.querySelector('.layer.front') || {dataset: {}}).dataset.id"


def _click(chrome, el_id):
    chrome.eval(f"document.getElementById('{el_id}').click()")


@needs_chrome
def test_control_panel_photo_controls(chrome, server, helper):
    for color in ((200, 40, 40), (40, 200, 40), (40, 40, 200), (200, 200, 40)):
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), color).save(buf, "JPEG")
        api.post(f"{server}/api/photos", files=[("files", ("p.jpg", buf.getvalue(), "image/jpeg"))])
    api.put(f"{server}/api/settings", json={"interval_s": 600, "transition": False})
    ids = [str(p["id"]) for p in api.get(f"{server}/api/photos").json()]
    _load(chrome, server)
    chrome.wait(f"{FRONT} === '{ids[0]}' && document.getElementById('splash').hidden")

    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    shown = chrome.eval("!document.getElementById('cp-photos').hidden")
    _click(chrome, "cp-photo-next")
    chrome.wait(f"{FRONT} === '{ids[1]}'")
    open_after_next = chrome.eval(OPEN)
    _click(chrome, "cp-photo-prev")
    chrome.wait(f"{FRONT} === '{ids[0]}'")

    _click(chrome, "cp-photo-pause")
    pause_label = chrome.eval("document.getElementById('cp-photo-pause').textContent")
    chrome.eval("__test.skip(601 * 1000)")
    _click(chrome, "cp-close")
    chrome.wait(HIDDEN)
    chrome.run("new Promise(r => setTimeout(r, 100))")
    held = chrome.eval(FRONT)

    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    _click(chrome, "cp-photo-pause")
    resume_label = chrome.eval("document.getElementById('cp-photo-pause').textContent")
    _click(chrome, "cp-close")
    chrome.wait(f"{FRONT} === '{ids[1]}' && {HIDDEN}")

    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    _click(chrome, "cp-photo-pause")
    _click(chrome, "cp-close")
    chrome.wait(HIDDEN)
    chrome.eval("__test.skip(60 * 60000)")
    chrome.run("__test.tick(15000)")
    chrome.wait(f"{FRONT} === '{ids[2]}' && {HIDDEN}")

    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    after_expiry = chrome.eval("document.getElementById('cp-photo-pause').textContent")
    _click(chrome, "cp-photo-hide")
    chrome.wait(f"{FRONT} === '{ids[3]}' && window.__inflight === 0")
    hidden_note = chrome.eval("document.getElementById('cp-photo-note').textContent")
    hide_sent = [s for s in _sent(chrome) if s["method"] == "PATCH"]
    enabled = {str(p["id"]): p["enabled"] for p in api.get(f"{server}/api/photos?all=true").json()}

    chrome.eval(
        "window.__realFetch = window.fetch; window.fetch = (u, o) => o && o.method === 'PATCH'"
        " ? Promise.resolve(new Response('', {status: 500})) : window.__realFetch(u, o)"
    )
    _click(chrome, "cp-photo-hide")
    chrome.wait(
        "document.getElementById('cp-photo-note').textContent === "
        "'Could not hide the photo. Try again.'"
    )
    chrome.wait(f"{FRONT} === '{ids[3]}' && window.__inflight === 0")
    chrome.eval("window.fetch = window.__realFetch")

    screen = api.get(f"{server}/api/screens").json()[0]["id"]
    api.put(f"{server}/api/settings", json={"channel": "screen", "screen_id": screen})
    chrome.wait("document.getElementById('cp-photos').hidden")

    api.put(f"{server}/api/settings", json={"channel": "photos"})
    chrome.wait("!document.getElementById('cp-photos').hidden")
    for photo_id in ids:
        api.delete(f"{server}/api/photos/{photo_id}")
    chrome.wait(
        "[...document.querySelectorAll('#cp-photos button')].filter(b => b.disabled).length === 4"
    )
    errors = chrome.eval("window.__errors")

    assert shown is True
    assert open_after_next is True
    assert pause_label == "Resume"
    assert held == ids[0]
    assert resume_label == "Pause"
    assert after_expiry == "Pause"
    assert hide_sent == [
        {"method": "PATCH", "url": f"/api/photos/{ids[2]}", "body": {"enabled": False}}
    ]
    assert enabled[ids[2]] is False
    assert hidden_note == "Hidden. Turn it back on from the phone Photos page."
    assert errors == []
