from app import events
from tests.chrome import needs_chrome
from tests.test_sound_player import SENT_QUEUE, _grip_drag, _qtext, _queue, _queue_page
from tests.test_tv_screen import SP_QUEUE, _json, _touch, _until, fake
from tests.test_tv_spotify_queue_edit import _path, edits

__all__ = ["fake", "edits"]


@needs_chrome
def test_a_swipe_off_the_handle_scrolls_the_page_and_moves_nothing(chrome, server, fake, edits):
    _queue_page(chrome, server, fake, 320)
    chrome.eval("document.getElementById('queue-group').scrollIntoView()")
    first = _queue(chrome, lambda o: o["scroll"] > 0)
    x, y = chrome.eval(
        "(() => { const b = document.querySelectorAll('#queue .sp-name')[1].getBoundingClientRect();"
        " return [b.left + 20, b.top + b.height / 2]; })()"
    )
    _touch(chrome, "touchStart", [{"x": x, "y": y}])
    for px, py in _path((x, y), (x, y + 200)):
        _touch(chrome, "touchMove", [{"x": px, "y": py}])
    _touch(chrome, "touchEnd", [])
    after = _queue(chrome, lambda o: o["scroll"] < first["scroll"])
    assert after["scroll"] < first["scroll"]
    assert after["texts"] == first["texts"]
    assert _json(chrome, SENT_QUEUE) == []


@needs_chrome
def test_a_queue_change_waits_until_the_drag_ends(chrome, server, fake, edits):
    first = _queue_page(chrome, server, fake)
    chrome.eval("document.getElementById('queue-group').scrollIntoView()")
    first = _queue(chrome, lambda o: o["scroll"] > 0)
    grip = first["grips"][1]
    _grip_drag(chrome, grip, (grip[0], grip[1] + 4))
    _queue(chrome, lambda o: o["held"])
    asked = len(fake.sent("GET", "/api/spotify/queue"))
    fake.queue = {"linked": True, "songs": SP_QUEUE[:1]}
    events.publish("spotify_changed")
    _until(lambda: len(fake.sent("GET", "/api/spotify/queue")), lambda n: n > asked)
    chrome.wait("!window.__inflight")
    during = _queue(chrome, lambda o: o["held"])
    _touch(chrome, "touchEnd", [])
    after = _queue(chrome, lambda o: len(o["texts"]) == 1)
    assert during["texts"] == first["texts"]
    assert after["texts"] == [_qtext(SP_QUEUE[0])]
    assert _json(chrome, SENT_QUEUE) == []
