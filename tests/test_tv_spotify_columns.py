import pytest

from app import events, spotify
from tests.chrome import api, needs_chrome
from tests.test_tv_screen import (  # noqa: F401
    SP_QUEUE,
    SP_SHOWN,
    _json,
    _show_screen,
    _sp_card,
    _sp_setup,
    _sp_tap,
    _until,
    fake,
)

HALVES = """JSON.stringify((() => {
  const c = document.querySelector('#screen .tv-card[data-kind="spotify"] .sp-full');
  if (!c) return null;
  const r = s => { const n = s === 'card' ? c : c.querySelector(s); if (!n) return null;
    const b = n.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
  const names = ['.sp-left', '.sp-side', '.sp-cover', '.sp-head', '.sp-progress', '.sp-transport', '.sp-modes',
    '.sp-volume', '[data-sp="speaker"]', '.sp-tabs'];
  const out = {};
  names.forEach(s => { out[s] = r(s); });
  out.card = r('card');
  return out;
})())"""

FIT = """JSON.stringify((() => {
  const card = document.querySelector('#screen .tv-card[data-kind="spotify"]');
  const shown = n => n.getClientRects().length > 0;
  const name = n => n.className || n.tagName;
  const all = [...card.querySelectorAll('*')].filter(shown);
  const over = [];
  all.forEach(n => {
    const p = n.parentElement;
    if (!p || n.closest('svg')) return;
    const a = n.getBoundingClientRect(), b = p.getBoundingClientRect();
    const scroller = getComputedStyle(p).overflowY === 'auto';
    if (a.left < b.left - 1 || a.right > b.right + 1 || (!scroller && (a.top < b.top - 1 || a.bottom > b.bottom + 1)))
      over.push(name(n) + ' in ' + name(p));
    if (n.scrollWidth > n.clientWidth + 1 && getComputedStyle(n).overflowX === 'visible')
      over.push('spill ' + name(n));
    [...p.children].filter(m => m !== n && shown(m) && !m.classList.contains('sp-msg')).forEach(m => {
      const c = m.getBoundingClientRect();
      if (a.left < c.right - 1 && c.left < a.right - 1 && a.top < c.bottom - 1 && c.top < a.bottom - 1)
        over.push('overlap ' + name(n) + ' / ' + name(m));
    });
  });
  const walk = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
  const small = [];
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    if (!t.textContent.trim() || !shown(t.parentElement)) continue;
    const px = parseFloat(getComputedStyle(t.parentElement).fontSize);
    if (px < 18) small.push(t.textContent.slice(0, 20) + ' ' + px);
  }
  const short = [...card.querySelectorAll('button, input, .sp-qrow, .sp-grip')].filter(shown)
    .filter(b => b.getBoundingClientRect().height < 48).map(name);
  const narrow = [...card.querySelectorAll('.sp-grip, [data-sp="remove"]')].filter(shown)
    .filter(b => b.getBoundingClientRect().width < 48).map(name);
  const rows = [...card.querySelectorAll('.sp-queue:not([hidden]) .sp-qrow')].map(r =>
    [...r.children].map(k => k.classList.contains('sp-grip') ? 'grip' : k.getAttribute('data-sp')).join());
  const pct = [...card.querySelectorAll('.sp-volume *')].filter(n => /%/.test(n.textContent)).length;
  return {over, small, short, narrow, rows, pct, h2: !!card.querySelector('h2')};
})())"""

SCROLL = """JSON.stringify([...document.querySelectorAll('.sp-queue, .sp-pls')]
  .map(u => [u.className, u.hidden, u.scrollTop, u.scrollHeight > u.clientHeight]))"""

LONG = "Long name " * 8


def _open(chrome, server, size=(1024, 600), shown=None):
    ids = _sp_setup(server, sizes=[(2, 2)])
    if shown:
        api.put(f"{server}/api/spotify/shown", json=shown).raise_for_status()
    chrome.size(*size)
    _show_screen(server, ids[(2, 2)])
    chrome.send("Page.navigate", {"url": f"{server}/tv"})


@needs_chrome
@pytest.mark.parametrize("size", [(1024, 600), (1920, 1080)])
def test_full_spotify_has_song_and_controls_left_and_lists_right(chrome, server, fake, size):  # noqa: F811
    _open(chrome, server, size)
    _sp_card(
        chrome, "Music 2x2", lambda o: o["rows"] and o["speaker"] and o["coverImg"] and o["queue"]
    )
    box = _until(lambda: _json(chrome, HALVES), lambda o: o and all(o.values()))
    assert box and all(box.values()), box
    left, side, card = box[".sp-left"], box[".sp-side"], box["card"]
    assert left[2] <= side[0] and side[2] <= card[2] + 1
    cover, head = box[".sp-cover"], box[".sp-head"]
    assert head[0] >= cover[2] and head[1] < cover[3]
    rows = [".sp-progress", ".sp-transport", ".sp-modes", ".sp-volume"]
    for name in rows:
        b = box[name]
        assert b[0] >= left[0] - 1 and b[2] <= left[2] + 1, (name, b, left)
    tops = [box[n][1] for n in rows]
    assert tops == sorted(tops) and tops[0] >= cover[3]
    speaker, vol = box['[data-sp="speaker"]'], box[".sp-volume"]
    assert speaker[1] >= vol[1] - 1 and speaker[3] <= vol[3] + 1 and speaker[2] >= vol[2] - 2
    assert box[".sp-tabs"][0] >= side[0] - 1


@needs_chrome
def test_full_spotify_long_names_fit_and_text_meets_the_floor(chrome, server, fake):  # noqa: F811
    fake.now = {
        **fake.now,
        "track": LONG,
        "artist": LONG,
        "album": LONG,
        "playlist": {"id": "pl-road", "name": LONG},
    }
    fake.queue = {
        "linked": True,
        "songs": [{**SP_QUEUE[0], "title": LONG, "artist": LONG}] + SP_QUEUE,
    }
    _open(chrome, server)
    _sp_card(
        chrome, "Music 2x2", lambda o: o["track"] == LONG and o["coverImg"] and o["queueThumbs"]
    )
    fit = _json(chrome, FIT)
    assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [], fit
    assert fit["narrow"] == [] and set(fit["rows"]) == {"grip,jump,remove"}, fit
    assert fit["pct"] == 0 and fit["h2"] is False
    _sp_tap(chrome, '[data-tab="playlists"]')
    _sp_card(chrome, "Music 2x2", lambda o: o["shownRows"])
    fit = _json(chrome, FIT)
    assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [], fit

    fake.now = {**fake.now, "on_board": False, "device": "Phone"}
    events.publish("spotify_changed")
    _sp_card(chrome, "Music 2x2", lambda o: o["device"] == "Playing on Phone")
    assert chrome.eval("!!document.querySelector('.sp-modes [data-sp=\"here\"]')")
    fit = _json(chrome, FIT)
    assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [], fit


@needs_chrome
def test_queue_messages_and_lists_keep_their_scroll(chrome, server, fake):  # noqa: F811
    many = [{**SP_QUEUE[i % 3], "title": f"Song {i}"} for i in range(30)]
    fake.queue = {"linked": True, "songs": many}
    shown = SP_SHOWN + [{"id": f"pl-{i}", "name": f"Mix {i}", "cover": None} for i in range(20)]
    _open(chrome, server, shown=shown)
    _sp_card(chrome, "Music 2x2", lambda o: len(o["queue"]) == 30 and len(o["rows"]) == len(shown))
    chrome.eval("document.querySelector('.sp-queue').scrollTop = 200")
    _sp_tap(chrome, '[data-tab="playlists"]')
    chrome.wait("!document.querySelector('.sp-pls').hidden")
    chrome.eval("document.querySelector('.sp-pls').scrollTop = 150")
    fake.now = {**fake.now, "album": "Another album"}
    events.publish("spotify_changed")
    _sp_card(chrome, "Music 2x2", lambda o: o["album"] == "Another album")
    pls = _json(chrome, SCROLL)
    _sp_tap(chrome, '[data-tab="queue"]')
    queue = _json(chrome, SCROLL)
    assert pls[1][1] is False and pls[1][2] == 150, pls
    assert queue[0][1] is False and queue[0][2] == 200, queue

    fake.queue = {"linked": True, "now": None, "songs": []}
    events.publish("spotify_changed")
    _sp_card(
        chrome, "Music 2x2", lambda o: o["queue"] == ["Nothing in the queue. Pick a playlist."]
    )
    fake.queue = {"linked": True, "needs_signin": True, "songs": []}
    events.publish("spotify_changed")
    _sp_card(
        chrome,
        "Music 2x2",
        lambda o: o["queue"] == ["Sign in to Spotify again on your phone: Settings."],
    )


@needs_chrome
def test_idle_full_spotify_has_wide_speaker_and_no_marked_playlist(chrome, server, fake):  # noqa: F811
    fake.now = {
        "linked": True,
        "playing": False,
        "track": None,
        "playlist": {"id": "pl-road", "name": "Road trip"},
    }
    _open(chrome, server)
    full = _sp_card(chrome, "Music 2x2", lambda o: o["rows"] and o["speaker"] and o["queueThumbs"])
    assert "idle" in full["layout"] and full["vol"] is None and full["from"] is None
    assert full["cur"] == [] and full["h2"] is None
    assert (
        chrome.eval("document.querySelector('[data-sp=\"speaker\"]').innerText.trim()")
        == "Speaker not connected"
    )
    fit = _json(chrome, FIT)
    assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [], fit


SMALL = """JSON.stringify((() => {
  const c = document.querySelector('#screen .tv-card[data-kind="spotify"]');
  const cover = c && c.querySelector('.sp-cover');
  if (!cover) return null;
  const s = getComputedStyle(cover);
  return {border: [s.borderTopWidth, s.borderTopColor, s.borderLeftColor, s.borderBottomColor, s.borderRightColor],
    words: [...c.querySelectorAll('.sp-transport .sp-btn')].map(b => [b.className, b.textContent,
      Math.round(b.getBoundingClientRect().height)])};
})())"""


def _small_fit(chrome, script=FIT):
    fit = _json(chrome, script)
    on_cover = ("sp-toggle", "sp-here")
    fit["over"] = [
        o
        for o in fit["over"]
        if not o.startswith("H2 in ") and not ("IMG" in o and any(b in o for b in on_cover))
    ]
    return fit


@needs_chrome
def test_small_spotify_sizes_match_the_full_look_and_fit(chrome, server, fake):  # noqa: F811
    ids = _sp_setup(server, sizes=[(2, 2), (2, 1), (1, 2), (1, 1)])
    chrome.size(1024, 600)
    _show_screen(server, ids[(2, 2)])
    chrome.send("Page.navigate", {"url": f"{server}/tv"})
    _sp_card(chrome, "Music 2x2", lambda o: o["rows"] and o["coverImg"])
    full = _json(chrome, SMALL)
    fake.now = {**fake.now, "track": LONG, "artist": LONG}
    events.publish("spotify_changed")
    for w, h in [(2, 1), (1, 2), (1, 1)]:
        title = f"Music {w}x{h}"
        _show_screen(server, ids[(w, h)])
        out = _sp_card(chrome, title, lambda o: o["track"] == LONG and o["coverImg"])
        look = _json(chrome, SMALL)
        assert look["border"] == full["border"], (title, look)
        if h == 1 and w == 1:
            assert out["toggleOnCover"] and look["words"] == []
        else:
            assert [b[:2] for b in look["words"]] == [b[:2] for b in full["words"]], (title, look)
            assert all(b[2] >= 48 for b in look["words"]), (title, look)
        fit = _small_fit(chrome)
        assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [] and fit["h2"], (
            title,
            fit,
        )

    _sp_tap(chrome, '.sp-cover [data-sp="toggle"]')
    _until(lambda: fake.sent("POST", "/api/spotify/pause"), bool)
    assert fake.sent("POST", "/api/spotify/pause")

    fake.now = {**fake.now, "on_board": False, "device": "Phone"}
    events.publish("spotify_changed")
    for w, h in [(2, 1), (1, 2), (1, 1)]:
        title = f"Music {w}x{h}"
        _show_screen(server, ids[(w, h)])
        _sp_card(chrome, title, lambda o: o["device"] == "Playing on Phone")
        fit = _small_fit(chrome)
        assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [], (title, fit)
        before = len(fake.sent("POST", "/api/spotify/play-here"))
        _sp_tap(chrome, '[data-sp="here"]')
        _until(lambda n=before: len(fake.sent("POST", "/api/spotify/play-here")) > n, bool)
        assert len(fake.sent("POST", "/api/spotify/play-here")) > before, title


@needs_chrome
def test_small_spotify_idle_and_stale_lines_cover_nothing(chrome, server, fake):  # noqa: F811
    ids = _sp_setup(server, sizes=[(2, 1), (1, 2), (1, 1)])
    playing = fake.now
    fake.now = spotify._empty()
    chrome.size(1024, 600)
    _show_screen(server, ids[(1, 1)])
    chrome.send("Page.navigate", {"url": f"{server}/tv"})
    out = _sp_card(
        chrome, "Music 1x1", lambda o: o["coverNone"] and o["track"] == "Nothing playing"
    )
    here = "!!document.querySelector('.sp-cover [data-sp=\"here\"]')"
    assert _until(lambda: chrome.eval(here), bool), out
    fit = _small_fit(chrome)
    assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [], fit
    assert (
        chrome.eval(
            "getComputedStyle(document.querySelector('.sp-cover [data-sp=\"here\"]')).opacity"
        )
        == "1"
    )

    fake.now = {
        **playing,
        "track": LONG,
        "artist": LONG,
        "on_board": False,
        "device": "Phone",
        "stale": True,
        "reason": "rate limited",
    }
    events.publish("spotify_changed")
    full_fit = FIT.replace(" && !m.classList.contains('sp-msg')", "")
    for w, h in [(2, 1), (1, 2), (1, 1)]:
        title = f"Music {w}x{h}"
        _show_screen(server, ids[(w, h)])
        _sp_card(
            chrome,
            title,
            lambda o: o["msg"] and o["track"] == LONG and o["device"] == "Playing on Phone",
        )
        fit = _small_fit(chrome, full_fit)
        assert fit["over"] == [] and fit["small"] == [] and fit["short"] == [], (title, fit)
        before = len(fake.sent("POST", "/api/spotify/play-here"))
        _sp_tap(chrome, '[data-sp="here"]')
        _until(lambda n=before: len(fake.sent("POST", "/api/spotify/play-here")) > n, bool)
        assert len(fake.sent("POST", "/api/spotify/play-here")) > before, title
