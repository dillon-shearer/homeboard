import base64
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from PIL import Image
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "shots"
SIZES = [(390, 844), (412, 915)]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def find_chrome() -> str:
    env = os.environ.get("CHROME_PATH")
    if env:
        return env
    local = os.environ.get("LOCALAPPDATA")
    if local:
        base = Path(local) / "ms-playwright"
        if base.is_dir():
            dirs = sorted((d.name for d in base.iterdir()), reverse=True)
            for prefix, rel in (
                (
                    "chromium_headless_shell-",
                    "chrome-headless-shell-win64/chrome-headless-shell.exe",
                ),
                ("chromium_headless_shell-", "chrome-win/headless_shell.exe"),
                ("chromium-", "chrome-win64/chrome.exe"),
                ("chromium-", "chrome-win/chrome.exe"),
            ):
                for d in dirs:
                    exe = base / d / rel
                    if d.startswith(prefix) and exe.is_file():
                        return str(exe)
    for p in (
        "C:/Program Files/Google/Chrome/Application/chrome.exe",
        "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if Path(p).is_file():
            return p
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    sys.exit("Chrome not found; set CHROME_PATH")


def photo_bytes(color, size) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", quality=85)
    return buf.getvalue()


def wait_ready(base: str, proc: subprocess.Popen) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            sys.exit("uvicorn exited early")
        try:
            if httpx.get(f"{base}/healthz", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    sys.exit("uvicorn did not start")


def seed(base: str) -> None:
    created = []
    for name, color, size in (
        ("sunset.jpg", (230, 120, 40), (1200, 800)),
        ("forest.jpg", (40, 140, 70), (800, 1200)),
    ):
        files = {"files": (name, photo_bytes(color, size), "image/jpeg")}
        r = httpx.post(f"{base}/api/photos", files=files, timeout=30)
        r.raise_for_status()
        created.extend(r.json()["created"])
    r = httpx.patch(f"{base}/api/photos/{created[-1]['id']}", json={"enabled": False})
    r.raise_for_status()


class Cdp:
    def __init__(self, ws):
        self.ws = ws
        self.n = 0

    def send(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        return self.n

    def call(self, method, **params):
        mid = self.send(method, **params)
        while True:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get("id") == mid:
                if "error" in msg:
                    sys.exit(f"{method} failed: {msg['error']}")
                return msg["result"]

    def eval(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            sys.exit(f"page error in {expr!r}: {r['exceptionDetails']}")
        return r["result"].get("value")

    def wait(self, expr, what):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.eval(expr):
                return
            time.sleep(0.1)
        sys.exit(f"timed out waiting for {what}")


def api_photos(base: str) -> dict:
    r = httpx.get(f"{base}/api/photos?all=1", timeout=10)
    r.raise_for_status()
    return {p["id"]: p for p in r.json()}


def wait_api(check, what: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.1)
    sys.exit(f"timed out waiting for {what}")


@contextmanager
def open_page(chrome: str, profile: Path, width: int, height: int):
    port = free_port()
    proc = subprocess.Popen(
        [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={profile}",
            f"--window-size={width},{height}",
            f"--remote-debugging-port={port}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = None
        deadline = time.monotonic() + 30
        while ws_url is None and time.monotonic() < deadline:
            try:
                targets = httpx.get(f"http://127.0.0.1:{port}/json", timeout=1).json()
                ws_url = next(t["webSocketDebuggerUrl"] for t in targets if t["type"] == "page")
            except (httpx.HTTPError, StopIteration, ValueError):
                time.sleep(0.2)
        if ws_url is None:
            sys.exit("Chrome DevTools did not start")
        with connect(ws_url, max_size=None, open_timeout=30) as ws:
            cdp = Cdp(ws)
            cdp.call("Page.enable")
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height,
                deviceScaleFactor=1,
                mobile=True,
            )
            yield cdp
            cdp.send("Browser.close")
        proc.wait(timeout=15)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


def capture(cdp: Cdp, out: Path, width: int, full: bool = False) -> None:
    params = {"format": "png"}
    if full:
        h = cdp.eval("document.documentElement.scrollHeight")
        params.update(
            captureBeyondViewport=True,
            clip={"x": 0, "y": 0, "width": width, "height": h, "scale": 1},
        )
    shot = cdp.call("Page.captureScreenshot", **params)
    out.write_bytes(base64.b64decode(shot["data"]))
    with Image.open(out) as img:
        if img.width != width:
            sys.exit(f"{out.name} is {img.width}px wide, expected {width}")
    print(f"wrote {out.relative_to(ROOT)}")


def wait_grid(cdp: Cdp, base: str) -> None:
    cdp.call("Page.navigate", url=f"{base}/admin/photos")
    cdp.wait(
        "document.querySelectorAll('#grid .tile img').length === 2 && "
        "[...document.querySelectorAll('#grid .tile img')].every(i => i.complete)",
        "the photo grid",
    )


def shoot(chrome: str, base: str, width: int, height: int, out: Path, profile: Path) -> None:
    with open_page(chrome, profile, width, height) as cdp:
        wait_grid(cdp, base)
        time.sleep(0.3)
        capture(cdp, out, width, full=True)


def drive_menu(chrome: str, base: str, out: Path, profile: Path) -> None:
    width, height = 390, 844
    with open_page(chrome, profile, width, height) as cdp:
        wait_grid(cdp, base)

        tile = "document.querySelector('#grid .tile.disabled')"
        off_id = cdp.eval(f"{tile}.getAttribute('data-id')")
        if off_id is None:
            sys.exit("no disabled tile to toggle")
        cdp.eval(f"{tile}.querySelector('button.tile-open').click()")
        cdp.wait("!document.getElementById('photo-dialog').hidden", "the photo window")
        cdp.eval("document.getElementById('caption-input').value = 'Forest'")
        cdp.eval("document.getElementById('photo-enabled').click()")
        cdp.eval("document.getElementById('photo-save').click()")
        wait_api(lambda: api_photos(base)[int(off_id)]["enabled"], "the save PATCH")
        if api_photos(base)[int(off_id)]["caption"] != "Forest":
            sys.exit("save did not send the caption")
        cdp.wait(
            f"!!document.querySelector('.tile[data-id=\"{off_id}\"]:not(.disabled) .badge-cc')",
            "the CC badge",
        )
        print(f"showed photo {off_id} and captioned it")

        first = "document.querySelector('#grid .tile')"
        del_id = cdp.eval(f"{first}.getAttribute('data-id')")
        cdp.eval(f"{first}.querySelector('button.tile-open').click()")
        cdp.wait("!document.getElementById('photo-dialog').hidden", "the photo window")
        labels = cdp.eval(
            "[...document.querySelectorAll('#photo-edit .buttons button')].map(b => b.textContent)"
        )
        if labels != ["Save", "Cancel", "Delete"]:
            sys.exit(f"photo window buttons are {labels}")
        time.sleep(0.3)
        capture(cdp, out, width)

        cdp.eval("document.getElementById('photo-delete').click()")
        cdp.wait("!document.getElementById('photo-confirm').hidden", "the delete confirm")
        cdp.eval("document.getElementById('confirm-delete').click()")
        wait_api(lambda: int(del_id) not in api_photos(base), "the DELETE")
        cdp.wait(
            f"!document.querySelector('.tile[data-id=\"{del_id}\"]') && "
            "document.querySelectorAll('#grid .tile').length === 1",
            "the tile removal",
        )
        print(f"deleted photo {del_id}")


_touch_clock = [0.0]


def touch(cdp: Cdp, kind: str, points: list) -> None:
    _touch_clock[0] = max(_touch_clock[0] + 0.02, time.time())
    cdp.call(
        "Input.dispatchTouchEvent", type=kind, touchPoints=points, timestamp=_touch_clock[0]
    )


SCREEN_NAMES = ["Kitchen", "Calendar", "Lists", "Music", "Weather", "Hall", "Living room wall"]

PANEL_OPEN = (
    "!document.getElementById('control-panel').hidden && "
    "document.getElementById('control-panel').style.transform === 'translateY(0px)' && "
    "!document.getElementById('control-panel').classList.contains('slide') && "
    "document.getElementById('cp-speaker-state').textContent === 'Connected'"
)

PANEL_CHECK = """(() => {
  const p = document.getElementById('control-panel');
  const body = p.querySelector('.cp-body');
  const bad = [];
  if (p.scrollHeight > p.clientHeight || body.scrollWidth > body.clientWidth ||
      body.scrollHeight > body.clientHeight) bad.push('the panel overflows');
  const inside = (r, o) => r.left >= o.left - 1 && r.right <= o.right + 1 &&
    r.top >= o.top - 1 && r.bottom <= o.bottom + 1;
  const meet = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 &&
    a.top < b.bottom - 1 && b.top < a.bottom - 1;
  const box = body.getBoundingClientRect();
  const groups = [...body.querySelectorAll('.w95-group')].filter(g => g.getClientRects().length);
  const name = g => g.querySelector('.w95-legend').textContent;
  const rects = groups.map(g => g.getBoundingClientRect());
  groups.forEach((g, i) => {
    if (!inside(rects[i], box)) bad.push(name(g) + ' leaves the panel');
    groups.forEach((h, j) => {
      if (j > i && meet(rects[i], rects[j])) bad.push(name(g) + ' overlaps ' + name(h));
    });
    g.querySelectorAll('button, input, ul, .cp-row, .cp-now-line, .cp-now-info, .cp-photo-note')
      .forEach(el => {
        if (!el.getClientRects().length || el.parentElement.closest('.cp-strip')) return;
        const r = el.getBoundingClientRect();
        if (!inside(r, rects[i])) bad.push((el.id || el.className) + ' leaves ' + name(g));
        if ((el.tagName === 'BUTTON' || el.tagName === 'INPUT') && r.height < 47.5)
          bad.push((el.id || el.className) + ' is under 48px tall');
      });
  });
  const tops = new Set([...document.querySelectorAll('#cp-screens > li')].map(li => li.offsetTop));
  if (tops.size !== 1) bad.push('Screens is ' + tops.size + ' rows');
  return bad;
})()"""


def open_panel(cdp: Cdp, ready: str, what: str) -> None:
    touch(cdp, "touchStart", [{"x": 500, "y": 80}])
    for y in range(120, 440, 40):
        touch(cdp, "touchMove", [{"x": 500, "y": y}])
        time.sleep(0.02)
    touch(cdp, "touchEnd", [])
    cdp.wait(f"{PANEL_OPEN} && {ready}", what)
    time.sleep(0.6)


def close_panel(cdp: Cdp) -> None:
    cdp.eval("document.getElementById('cp-close').click()")
    cdp.wait("document.getElementById('control-panel').hidden", "the Control Panel to close")


def check_panel(cdp: Cdp, out: Path, state: str) -> None:
    shot = cdp.call("Page.captureScreenshot", format="png")
    out.write_bytes(base64.b64decode(shot["data"]))
    with Image.open(out) as img:
        if img.size != (1024, 600):
            sys.exit(f"{out} is {img.size}, expected 1024x600")
    print(f"wrote {out}")
    bad = cdp.eval(PANEL_CHECK)
    if bad:
        sys.exit(f"Control Panel ({state}) at 1024x600: " + "; ".join(bad))


def shoot_panel(chrome: str, base: str, out: Path, profile: Path, now: dict) -> None:
    width, height = 1024, 600
    screens = httpx.get(f"{base}/api/screens", timeout=10).json()
    for name in SCREEN_NAMES[: max(0, 8 - len(screens))]:
        httpx.post(f"{base}/api/screens", json={"name": name}, timeout=10).raise_for_status()
    screen_id = httpx.get(f"{base}/api/screens", timeout=10).json()[0]["id"]
    with open_page(chrome, profile, width, height) as cdp:
        cdp.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=1)
        cdp.call("Page.navigate", url=f"{base}/")
        cdp.wait(
            "!!document.querySelector('.layer.front') && document.getElementById('splash').hidden",
            "the first photo",
        )
        open_panel(
            cdp,
            "document.querySelectorAll('#cp-screens .cp-icon').length === 9 && "
            "!document.getElementById('cp-now').hidden && "
            "!document.getElementById('cp-now-here').hidden && "
            "!document.getElementById('cp-photos').hidden",
            "the open Control Panel",
        )
        check_panel(cdp, out, "Photos with music and 8 screens")
        cdp.eval("document.getElementById('cp-settings').click()")
        cdp.wait(
            "!document.getElementById('cp-kiosk').hidden && "
            "document.getElementById('cp-kiosk-interval_s').textContent !== ''",
            "the open Settings dialog",
        )
        for tab in ("photos", "text", "board"):
            cdp.eval(f"document.getElementById('cp-tab-{tab}').click()")
            cdp.wait(f"!document.getElementById('cp-pane-{tab}').hidden", f"the {tab} tab")
            time.sleep(0.2)
            over = cdp.eval(
                "(d => d.scrollHeight > d.clientHeight || d.getBoundingClientRect().bottom > "
                f"{height})(document.querySelector('#cp-kiosk .cp-dialog')) || "
                "(p => p.scrollHeight > p.clientHeight || p.scrollWidth > p.clientWidth)"
                f"(document.getElementById('cp-pane-{tab}'))"
            )
            if over:
                sys.exit(f"Settings dialog {tab} tab overflows at {width}x{height}")
            dialog = out.with_name(f"{out.stem}-settings-{tab}.png")
            shot = cdp.call("Page.captureScreenshot", format="png")
            dialog.write_bytes(base64.b64decode(shot["data"]))
            print(f"wrote {dialog}")
        cdp.eval("document.getElementById('cp-kiosk-done').click()")
        close_panel(cdp)

        now["value"] = {"linked": True, "playing": False}
        r = httpx.put(
            f"{base}/api/settings", json={"channel": "screen", "screen_id": screen_id}, timeout=10
        )
        r.raise_for_status()
        cdp.wait(
            "document.getElementById('channel').style.transform === 'translateX(0px)' && "
            "document.getElementById('channel').contentDocument && "
            "document.getElementById('channel').contentDocument.readyState === 'complete' && "
            "document.elementFromPoint(500, 80) === document.getElementById('channel')",
            "the TV screen",
        )
        time.sleep(0.5)
        open_panel(
            cdp,
            "document.getElementById('cp-now').hidden && "
            "document.getElementById('cp-photos').hidden && "
            "!!document.querySelector('#cp-screens .cp-icon.on')",
            "the Control Panel on a TV screen",
        )
        check_panel(cdp, out.with_name(f"{out.stem}-screen.png"), "TV screen with no music")
        close_panel(cdp)

        now["value"] = {"linked": False}
        httpx.put(f"{base}/api/settings", json={"channel": "photos"}, timeout=10).raise_for_status()
        cdp.wait(
            "document.getElementById('channel').style.transform === 'translateX(100vw)'",
            "the Photos channel",
        )
        time.sleep(0.5)
        open_panel(
            cdp,
            "document.getElementById('cp-now').hidden && "
            "!document.getElementById('cp-photos').hidden",
            "the Control Panel with Spotify not linked",
        )
        check_panel(cdp, out.with_name(f"{out.stem}-unlinked.png"), "Spotify not linked")


def panel_main(out_dir: Path) -> None:
    sys.path.insert(0, str(ROOT))
    import uvicorn
    from fastapi.responses import JSONResponse

    from app import routes_sound, spotify, weather
    from app.main import create_app

    def helper(method, path, timeout=5):
        return JSONResponse({"speaker": {"connected": True, "name": "Soundbar"}})

    def offline(url):
        raise OSError(f"offline in shots: {url}")

    now = {
        "value": {
            "linked": True,
            "playing": True,
            "track": "Bohemian Rhapsody - Remastered 2011 Edition With A Very Long Title",
            "artist": "Queen",
            "volume": 45,
            "device": "Kitchen phone",
            "on_board": False,
        }
    }

    def now_playing(data_dir, fresh=False):
        return now["value"]

    routes_sound.helper = helper
    spotify.now_playing = now_playing
    weather.fetch_json = offline
    chrome = find_chrome()
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="homeboard-shot-"))
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(create_app(tmp / "data"), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started:
            if time.monotonic() > deadline:
                sys.exit("uvicorn did not start")
            time.sleep(0.1)
        seed(base)
        shoot_panel(chrome, base, out_dir / "control-panel-1024.png", tmp / "chrome-panel", now)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--control-panel":
        panel_main(Path(sys.argv[2]))
        return
    chrome = find_chrome()
    SHOTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="homeboard-shot-"))
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, HOMEBOARD_DATA=str(tmp / "data"))
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=env,
    )
    try:
        wait_ready(base, proc)
        seed(base)
        for width, height in SIZES:
            shoot(
                chrome,
                base,
                width,
                height,
                SHOTS / f"admin-{width}.png",
                tmp / f"chrome-{width}",
            )
        drive_menu(chrome, base, SHOTS / "admin-390-menu.png", tmp / "chrome-menu")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
