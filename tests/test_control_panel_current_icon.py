from tests.chrome import api, needs_chrome
from tests.test_control_panel import DOWN, OPEN, _load, _swipe, helper

__all__ = ["helper"]

CURRENT = """(() => {
  const strip = document.getElementById('cp-screens').getBoundingClientRect();
  return [...document.querySelectorAll('#cp-screens .cp-icon.on')].map(b => {
    const r = b.getBoundingClientRect();
    const label = b.querySelector('.w95-icon-label');
    return {name: b.textContent, inView: r.left >= strip.left - 1 && r.right <= strip.right + 1,
      cut: label.scrollWidth > label.clientWidth, fits: label.getBoundingClientRect().width <= r.width,
      overflow: getComputedStyle(label).textOverflow};
  });
})()"""


@needs_chrome
def test_current_screen_icon_is_marked_and_in_view_on_open(chrome, server, helper):
    for n in range(8):
        api.post(f"{server}/api/screens", json={"name": f"Room {n}"})
    name = "A very long screen name for the back hall"
    last = api.post(f"{server}/api/screens", json={"name": name}).json()
    api.put(f"{server}/api/settings", json={"channel": "screen", "screen_id": last["id"]})
    _load(chrome, server)
    chrome.wait("document.getElementById('channel').style.transform === 'translateX(0px)'")
    chrome.eval(
        "new Promise(done => { const f = document.getElementById('channel');"
        " f.contentDocument.readyState === 'complete' ? done(true) : f.onload = () => done(true); })"
    )
    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)

    assert chrome.eval(CURRENT) == [
        {"name": name, "inView": True, "cut": True, "fits": True, "overflow": "ellipsis"}
    ]


@needs_chrome
def test_current_icon_follows_a_channel_change_while_the_panel_is_open(chrome, server, helper):
    screen = api.post(f"{server}/api/screens", json={"name": "Kitchen"}).json()
    _load(chrome, server)
    _swipe(chrome, 500, DOWN)
    chrome.wait(OPEN)
    marked = (
        "[...document.querySelectorAll('#cp-screens .cp-icon')]"
        ".filter(b => b.classList.contains('on') || b.hasAttribute('aria-current'))"
        ".map(b => [b.textContent, b.getAttribute('aria-current')])"
    )
    assert chrome.eval(marked) == [["Photos", "true"]]

    api.put(f"{server}/api/settings", json={"channel": "screen", "screen_id": screen["id"]})
    chrome.wait("document.getElementById('cp-photos').hidden")
    assert chrome.eval(marked) == [["Kitchen", "true"]]
    assert chrome.eval(OPEN)
