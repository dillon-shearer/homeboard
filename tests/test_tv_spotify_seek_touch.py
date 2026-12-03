import httpx

from tests.chrome import _Chrome, needs_chrome, server  # noqa: F401
from tests.test_tv_touchscreen import HEIGHT, SPOTIFY_STUB, WIDTH, _show

BAR = (
    "(() => { const s = document.querySelector('.sp-seek:not(:disabled)'); if (!s) return null;"
    " const r = s.getBoundingClientRect(); return {x: r.left, y: r.top + r.height / 2, w: r.width}; })()"
)

CONTROLS = (
    "['[data-sp=\"shuffle\"]', '[data-sp=\"repeat\"]', '.sp-seek']"
    ".map(s => document.querySelector(s).disabled)"
)


def _touch(chrome, kind, x=None, y=None):
    points = [] if x is None else [{"x": x, "y": y}]
    chrome.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})


@needs_chrome
def test_finger_drag_sends_one_seek_and_stale_state_disables(server, tmp_path):  # noqa: F811
    chrome = _Chrome(tmp_path / "chrome", WIDTH, HEIGHT)
    try:
        chrome.send("Page.addScriptToEvaluateOnNewDocument", {"source": SPOTIFY_STUB})
        chrome.touch(True)
        screen = httpx.post(f"{server}/api/screens", json={"name": "Spotify"}).json()
        httpx.post(
            f"{server}/api/screens/{screen['id']}/widgets",
            json={"kind": "spotify", "col": 0, "row": 0, "w": 2, "h": 2},
        ).raise_for_status()
        _show(server, chrome, screen)
        bar = chrome.wait(BAR)
        y = bar["y"]
        _touch(chrome, "touchStart", bar["x"] + bar["w"] * 0.2, y)
        for part in (0.3, 0.4, 0.5):
            _touch(chrome, "touchMove", bar["x"] + bar["w"] * part, y)
        elapsed = chrome.wait(
            "(t => t !== '1:00' && t)(document.querySelector('.sp-elapsed').textContent)"
        )
        held = chrome.eval("window.__spot.length")
        _touch(chrome, "touchEnd")
        chrome.wait("window.__spot.length")
        chrome.run("new Promise(r => setTimeout(() => r(true), 500))")
        sent = chrome.eval("window.__spot")
        chrome.wait("window.__test.waiting(15000) > 0 || window.__test.waiting(3000) > 0")
        chrome.eval(
            "window.__now = Object.assign(window.__song('First song', 60000), {stale: true});"
            " window.__test.fire(15000); window.__test.fire(3000)"
        )
        disabled = chrome.wait(f"(d => d.every(Boolean) && d)({CONTROLS})")
        errors = chrome.eval("window.__errors")
    finally:
        chrome.close()
    assert held == 0
    assert elapsed in ("1:39", "1:40", "1:41")
    assert [s["url"] for s in sent] == ["/api/spotify/seek"]
    assert abs(sent[0]["body"]["ms"] - 100000) <= 5000
    assert disabled == [True, True, True]
    assert errors == []
