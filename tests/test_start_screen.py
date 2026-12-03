import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import create_app
from tests.chrome import api, needs_chrome, phone_overflow

ROOT = Path(__file__).resolve().parent.parent / "app"
WIN95 = (ROOT / "static" / "win95.css").read_text()
PAGES = [
    "/admin",
    "/admin/photos",
    "/admin/lists",
    "/admin/calendar",
    "/admin/settings",
    "/admin/about",
]
TUNNEL = {"X-Homeboard-Tunnel": "1", "CF-Connecting-IP": "203.0.113.7"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


@pytest.fixture
def tunnel_client(tmp_path, monkeypatch):
    hash_file = tmp_path / "tunnel-password"
    hash_file.write_text(auth.hash_password("letmein") + "\n")
    monkeypatch.setenv("HOMEBOARD_PASSWORD_FILE", str(hash_file))
    with TestClient(create_app(tmp_path / "data"), base_url="https://board.example.com") as c:
        yield c


@pytest.mark.parametrize("path", PAGES)
def test_admin_pages_return_200(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "/static/win95.css?v=" in r.text


def test_start_links_to_photos_and_about(client):
    page = client.get("/admin").text
    assert 'href="/admin/photos"' in page
    assert 'href="/admin/calendar"' in page
    assert "Coming soon" not in page
    assert ">Notes<" not in page and "Grocery List" not in page


def test_start_has_no_app_group_and_a_small_about_link(client):
    page = client.get("/admin").text
    assert "group-app" not in page and ">App<" not in page
    assert page.count('href="/admin/about"') == 1
    assert '<a href="/admin/about">About this board...</a>' in page
    for icons in re.findall(r'<ul class="w95-icons">.*?</ul>', page, re.DOTALL):
        assert "/admin/about" not in icons


def test_enabled_icons_have_no_subtext(client):
    page = client.get("/admin").text
    enabled = re.findall(r'<a class="w95-icon".*?</a>', page, re.DOTALL)
    assert enabled
    for icon in enabled:
        assert "w95-icon-note" not in icon


def test_start_status_refreshes_every_ten_seconds():
    ui = (ROOT / "static" / "ui.js").read_text()
    assert '"/api/status"' in ui
    assert "STATUS_MS = 10000" in ui and "every(load, STATUS_MS)" in ui
    assert '"Display online"' in ui and '"Display offline"' in ui
    assert "Ui.status(" in (ROOT / "static" / "start.js").read_text()


def test_photos_keeps_controls_and_back_link(client):
    page = client.get("/admin/photos").text
    assert 'type="file"' in page
    assert '<a class="w95-back" href="/admin">Start</a>' in page
    for el in ("<dt>Name</dt>", "<dt>IP address</dt>", "<dt>Free space</dt>", 'href="/docs"'):
        assert el not in page


def test_about_page(client):
    page = client.get("/admin/about").text
    for label in ("Name", "IP address", "Free space", "Version"):
        assert f"<dt>{label}</dt>" in page
    assert 'href="/docs"' not in page
    assert '<a class="w95-back" href="/admin">Start</a>' in page


def test_no_dark_mode_or_rounded_corners():
    for text in (
        WIN95,
        (ROOT / "templates" / "start.html").read_text(),
        (ROOT / "templates" / "about.html").read_text(),
        (ROOT / "templates" / "admin.html").read_text(),
        (ROOT / "static" / "admin.css").read_text(),
    ):
        assert "prefers-color-scheme" not in text
        assert "border-radius" not in text


@pytest.mark.parametrize("path", PAGES)
def test_tunnel_gate_demands_password(tunnel_client, path):
    r = tunnel_client.get(path, headers=TUNNEL, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/login?next=" + path)
    ok = tunnel_client.post(
        "/login",
        data={"password": "letmein", "next": path},
        headers=TUNNEL,
        follow_redirects=False,
    )
    assert ok.status_code == 303 and ok.headers["location"] == path
    assert tunnel_client.get(path, headers=TUNNEL).status_code == 200


def test_start_has_five_icons_and_no_tv_controls(client):
    page = client.get("/admin").text
    icons = re.findall(
        r'<a class="w95-icon" href="([^"]+)">.*?<span class="w95-icon-label">([^<]+)<',
        page,
        re.DOTALL,
    )
    assert icons == [
        ("/admin/photos", "Photos"),
        ("/admin/calendar", "Calendar"),
        ("/admin/lists", "Lists"),
        ("/admin/settings", "Settings"),
        ("/admin/sound", "Sound"),
    ]
    assert page.count('class="w95-icon"') == 5
    for gone in ('id="channel-timeout"', 'id="weather-location"', 'id="clock-size"'):
        assert gone not in page
    gear = re.search(r'<a class="w95-icon" href="/admin/settings">.*?</a>', page, re.DOTALL)
    assert '<svg class="w95-icon-img" viewBox="0 0 32 32" aria-hidden="true">' in gear.group(0)
    assert ">TV<" not in page and 'href="/admin/tv"' not in page


def test_start_js_is_only_the_status_poll():
    js = (ROOT / "static" / "start.js").read_text()
    assert "Ui.status(" in js
    for gone in ("/api/screens", "/api/settings", "tv-stops", "channel-timeout", "name-dialog"):
        assert gone not in js


def test_screen_dialog_styles_live_in_win95():
    for sel in (".modal", ".modal-backdrop", ".dialog", ".title-close", ".buttons"):
        assert re.search(r"(?m)^" + re.escape(sel) + r" \{", WIN95), sel
    assert ".modal[hidden]" in WIN95


def test_screen_rename_and_order_api(client):
    first = client.get("/api/screens").json()[0]["id"]
    second = client.post("/api/screens", json={"name": "Chores"}).json()["id"]
    r = client.put("/api/screens/order", json={"ids": [second, first]})
    assert [s["id"] for s in r.json()][:2] == [second, first]
    r = client.patch(f"/api/screens/{second}", json={"name": "Fridge"})
    assert r.json()["name"] == "Fridge"
    assert client.get("/api/screens").json()[0]["name"] == "Fridge"
    r = client.put("/api/settings", json={"channel": "screen", "screen_id": second})
    assert (r.json()["channel"], r.json()["screen_id"]) == ("screen", second)


def _wait(fn, tries=200):
    out = None
    for _ in range(tries):
        out = fn()
        if out:
            return out
        time.sleep(0.05)
    raise AssertionError("condition never held")


@needs_chrome
def test_start_window_and_about_fit_320_wide(chrome, server):
    api.post(
        f"{server}/api/screens", json={"name": "Supercalifragilisticexpialidocious screen name"}
    )
    chrome.touch(True, 5)
    chrome.size(320, 800)
    chrome.send("Page.navigate", {"url": f"{server}/admin"})
    _wait(lambda: chrome.eval("document.querySelectorAll('[data-screen-id]').length") > 1)
    assert phone_overflow(chrome) == []
    chrome.eval("document.getElementById('screens-edit').click()")
    assert phone_overflow(chrome) == []
    chrome.eval("document.querySelector('[data-edit-screen]').children[1].click()")
    _wait(lambda: chrome.eval("document.querySelectorAll('#screen-layout .cell').length") > 0)
    assert phone_overflow(chrome) == []
    chrome.send("Page.navigate", {"url": f"{server}/admin/about"})
    _wait(lambda: chrome.eval("(document.getElementById('version') || {}).textContent"))
    assert phone_overflow(chrome) == []


@needs_chrome
def test_start_polls_status_once_and_not_while_hidden(chrome, server):
    chrome.size(412, 900)
    chrome.send("Page.navigate", {"url": f"{server}/admin"})
    polls = "performance.getEntriesByType('resource').filter(e => e.name.endsWith('/api/status')).length"
    _wait(
        lambda: chrome.eval("document.getElementById('photo-count').textContent !== 'Loading...'")
    )
    _wait(lambda: chrome.eval("window.__inflight === 0"))
    before = chrome.eval(polls)
    chrome.run("__test.tick(10000)")
    _wait(lambda: chrome.eval("window.__inflight === 0"))
    once = chrome.eval(polls) - before
    chrome.eval(
        "Object.defineProperty(document, 'visibilityState', {value: 'hidden', configurable: true})"
    )
    chrome.run("__test.tick(10000)")
    hidden = chrome.eval(polls) - before - once
    assert before == 1 and once == 1 and hidden == 0
