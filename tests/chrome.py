import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from websockets.sync.client import connect

from app import weather
from app.main import create_app

CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def _chrome():
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    for path in CHROME_PATHS:
        if Path(path).exists():
            return path
    return None


class _KeepOpen(httpx.HTTPTransport):
    def __exit__(self, *args):
        pass

    def close(self):
        pass


_transport = _KeepOpen()


def api_at(base=""):
    return httpx.Client(base_url=base, transport=_transport, timeout=30)


api = api_at()

WAIT_SLACK_S = 30

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
needs_chrome = pytest.mark.skipif(_chrome() is None, reason="chrome not installed")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


HOOKS = """(() => {
  const realSet = window.setTimeout, realClear = window.clearTimeout;
  const realEvery = window.setInterval, realNow = Date.now;
  const timers = new Map(), every = [], heard = {}, pending = [];
  let skipped = 0;
  window.__sent = [];
  window.__errors = [];
  window.addEventListener("error", (e) => window.__errors.push(String(e.message)));
  window.addEventListener("unhandledrejection", (e) => window.__errors.push(String(e.reason)));
  const realError = console.error;
  console.error = function (...args) {
    window.__errors.push(args.join(" "));
    realError.apply(console, args);
  };
  const realFetch = window.fetch;
  window.__inflight = 0;
  window.fetch = function (url, opts) {
    opts = opts || {};
    if (opts.method && opts.method !== "GET") {
      const body = typeof opts.body === "string" ? JSON.parse(opts.body) : null;
      window.__sent.push({method: opts.method, url: String(url), body: body});
    }
    window.__inflight += 1;
    const done = () => { window.__inflight -= 1; };
    const out = realFetch.apply(this, arguments);
    out.then(done, done);
    return out;
  };
  window.setTimeout = function (fn, ms, ...args) {
    const id = realSet.call(window, () => { timers.delete(id); fn(...args); }, ms);
    timers.set(id, {fn, ms: ms || 0, args});
    return id;
  };
  window.clearTimeout = function (id) { timers.delete(id); realClear.call(window, id); };
  window.setInterval = function (fn, ms, ...args) {
    every.push({fn, ms, args});
    return realEvery.call(window, fn, ms, ...args);
  };
  Date.now = () => realNow() + skipped;
  if (window.EventSource) {
    const listen = EventSource.prototype.addEventListener;
    EventSource.prototype.addEventListener = function (type, fn, opts) {
      return listen.call(this, type, function (e) {
        heard[type] = (heard[type] || 0) + 1;
        const out = fn.call(this, e);
        pending.push(Promise.resolve(out));
        return out;
      }, opts);
    };
  }
  window.__test = {
    heard: (type) => heard[type] || 0,
    settle: () => Promise.all(pending.splice(0)).then(() => true),
    waiting: (ms) => [...timers.values()].filter((t) => t.ms === ms).length,
    fire: (ms) => {
      for (const [id, t] of [...timers]) {
        if (t.ms !== ms) continue;
        timers.delete(id);
        realClear.call(window, id);
        t.fn(...t.args);
      }
      return true;
    },
    tick: (ms) => Promise.all(every.filter((t) => t.ms === ms).map((t) => t.fn(...t.args)))
      .then(() => true),
    skip: (ms) => { skipped += ms; return true; },
  };
})();"""


LAYOUT_JS = """(rootSel) => {
  const BOX = '.w95-window, .w95-body, .w95-group, .cp-kiosk-frame, .cp-kiosk-pane, ' +
    '.tv-card, .tv-up';
  const ITEM = 'button, input, select, textarea, label, [role=switch]';
  const LEGEND = '.w95-legend, .tv-card > h2, .tv-up > h3';
  const root = document.querySelector(rootSel);
  if (!root) return [rootSel + ' is missing'];
  const bad = new Set();
  const shown = el => el.getClientRects().length > 0 &&
    getComputedStyle(el).visibility !== 'hidden';
  const scrolls = el => /auto|scroll/.test(getComputedStyle(el).overflowX + ' ' +
    getComputedStyle(el).overflowY);
  const ownText = el => [...el.childNodes].filter(n => n.nodeType === 3)
    .map(n => n.textContent).join('').trim();
  const name = el => {
    if (el.id) return el.id;
    const label = (el.dataset && el.dataset.kind ? el.dataset.kind + ' card' : '') ||
      [...el.classList].find(c => /^(cp|tv|sp|wx)-/.test(c)) ||
      [...el.classList].find(c => !c.startsWith('w95-')) || el.classList[0] ||
      el.tagName.toLowerCase();
    const text = ownText(el).slice(0, 24);
    return text ? label + ' "' + text + '"' : label;
  };
  const boxOf = el => {
    const up = el.parentElement && el.parentElement.closest(BOX);
    return up && root.contains(up) ? up : root;
  };
  const inScroller = (el, stop) => {
    for (let n = el.parentElement; n && n !== stop.parentElement; n = n.parentElement) {
      if (scrolls(n)) return true;
    }
    return false;
  };
  const inside = (r, o) => r.left >= o.left - 1 && r.right <= o.right + 1 &&
    r.top >= o.top - 1 && r.bottom <= o.bottom + 1;
  const meet = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
    Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
  const all = [root, ...root.querySelectorAll('*')].filter(shown);
  const screen = {left: 0, top: 0, right: innerWidth, bottom: innerHeight};
  const boxes = all.filter(el => el.matches(BOX) || el === root);
  boxes.forEach(el => {
    if (!inScroller(el, root) && !inside(el.getBoundingClientRect(), screen))
      bad.add(name(el) + ' leaves the viewport');
  });
  const families = new Map();
  boxes.filter(el => el !== root).forEach(el => {
    const up = boxOf(el);
    if (!families.has(up)) families.set(up, []);
    families.get(up).push(el);
  });
  families.forEach(kids => kids.forEach((a, i) => kids.slice(i + 1).forEach(b => {
    if (meet(a.getBoundingClientRect(), b.getBoundingClientRect()))
      bad.add(name(b) + ' overlaps ' + name(a));
  })));
  const solid = el => !el.matches(LEGEND) && getComputedStyle(el).position !== 'fixed' &&
    el.getBoundingClientRect().width > 1 && el.getBoundingClientRect().height > 1;
  all.forEach(up => {
    const kids = [...up.children].filter(k => k instanceof HTMLElement && shown(k) && solid(k));
    kids.forEach((a, i) => kids.slice(i + 1).forEach(b => {
      if (a.matches(BOX) && b.matches(BOX)) return;
      if (meet(a.getBoundingClientRect(), b.getBoundingClientRect()))
        bad.add(name(b) + ' overlaps ' + name(a));
    }));
  });
  all.forEach(el => {
    if (el === root || el.matches(LEGEND)) return;
    if (!(el.matches(BOX) || el.matches(ITEM) || ownText(el))) return;
    const up = boxOf(el);
    if (inScroller(el, up)) return;
    if (!inside(el.getBoundingClientRect(), up.getBoundingClientRect()))
      bad.add(name(el) + ' leaves ' + name(up));
  });
  const trimmed = el => {
    const cs = getComputedStyle(el);
    return cs.textOverflow === 'ellipsis' || cs.webkitLineClamp !== 'none';
  };
  const spills = (el, wide, tall) => {
    const r = el.getBoundingClientRect();
    const left = r.left + el.clientLeft, top = r.top + el.clientTop;
    const out = q => (wide && (q.left < left - 1 || q.right > left + el.clientWidth + 1)) ||
      (tall && (q.top < top - 1 || q.bottom > top + el.clientHeight + 1));
    const kids = [...el.querySelectorAll('*')].filter(k => shown(k) && !inScroller(k, el));
    if (kids.some(k => out(k.getBoundingClientRect()))) return true;
    return [el, ...kids].some(k => !trimmed(k) && [...k.childNodes].some(n => {
      if (n.nodeType !== 3 || !n.textContent.trim()) return false;
      const range = document.createRange();
      range.selectNodeContents(n);
      return out(range.getBoundingClientRect());
    }));
  };
  all.forEach(el => {
    if (el.matches('input, select, textarea')) return;
    if (!el.clientWidth && !el.clientHeight) return;
    const cs = getComputedStyle(el);
    const wide = el.scrollWidth > el.clientWidth + 1 && /hidden|clip/.test(cs.overflowX) &&
      cs.textOverflow !== 'ellipsis';
    const tall = el.scrollHeight > el.clientHeight + 1 && /hidden|clip/.test(cs.overflowY) &&
      cs.webkitLineClamp === 'none';
    if ((wide || tall) && spills(el, wide, tall))
      bad.add(name(el) + ' is cut off and cannot scroll');
  });
  return [...bad];
}"""


def layout_problems(chrome, root_selector):
    return chrome.eval(f"({LAYOUT_JS})({json.dumps(root_selector)})")


SIDEWAYS_JS = """(() => {
  const w = innerWidth;
  const shown = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const scrolls = el => /auto|scroll/.test(getComputedStyle(el).overflowX);
  const name = el => el.id || [...el.classList].join('.') || el.tagName.toLowerCase();
  const bad = [];
  if (document.documentElement.scrollWidth > w) bad.push('page is ' + document.documentElement.scrollWidth + ' wide');
  document.querySelectorAll('body *').forEach(el => {
    if (!shown(el)) return;
    if (scrolls(el) && el.scrollWidth > el.clientWidth + 1) bad.push(name(el) + ' scrolls sideways');
    const r = el.getBoundingClientRect();
    if (r.right > w + 1 || r.left < -1) bad.push(name(el) + ' leaves the screen');
  });
  return bad;
})()"""


def phone_overflow(chrome):
    return chrome.eval(SIDEWAYS_JS)


def _offline(url):
    raise OSError(f"offline in tests: {url}")


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(weather, "fetch_json", _offline)
    port = _free_port()
    config = uvicorn.Config(
        create_app(tmp_path / "data"), host="127.0.0.1", port=port, log_level="error"
    )
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    until = time.monotonic() + WAIT_SLACK_S
    while not srv.started and time.monotonic() < until:
        time.sleep(0.05)
    assert srv.started, "test server did not start"
    yield base
    srv.should_exit = True
    thread.join(timeout=10)


class _Chrome:
    def __init__(self, profile, width, height):
        self.proc = subprocess.Popen(
            [
                _chrome(),
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=BackForwardCache",
                "--remote-debugging-port=0",
                f"--user-data-dir={profile}",
                f"--window-size={width},{height}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        port_file = Path(profile) / "DevToolsActivePort"
        text = ""
        for _ in range(200):
            try:
                text = port_file.read_text().strip()
            except OSError:
                text = ""
            if text:
                break
            time.sleep(0.05)
        port = text.split()[0]
        pages = httpx.get(f"http://127.0.0.1:{port}/json/list").json()
        url = next(p["webSocketDebuggerUrl"] for p in pages if p["type"] == "page")
        self.ws = connect(url, max_size=None)
        self.next_id = 0
        self.size(width, height)
        self.send("Page.enable")
        self.send("Page.addScriptToEvaluateOnNewDocument", {"source": HOOKS})

    def size(self, width, height):
        self.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
        )

    def touch(self, enabled=True, points=1):
        self.send(
            "Emulation.setTouchEmulationEnabled", {"enabled": enabled, "maxTouchPoints": points}
        )

    def send(self, method, params=None):
        self.next_id += 1
        self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get("id") == self.next_id:
                return msg.get("result", {})

    def eval(self, expr):
        return self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})[
            "result"
        ].get("value")

    def run(self, expr):
        return self.send(
            "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}
        )["result"].get("value")

    def wait(self, expr, tries=200, slack=WAIT_SLACK_S):
        until = time.monotonic() + slack
        while True:
            value = self.eval(expr)
            if value:
                return value
            tries -= 1
            if tries <= 0 and time.monotonic() > until:
                raise AssertionError(expr)
            time.sleep(0.05)

    def close(self):
        try:
            self.ws.close()
        finally:
            self.proc.kill()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    chrome = _Chrome(tmp_path_factory.mktemp("chrome"), 1920, 1080)
    yield chrome
    chrome.close()


@pytest.fixture
def chrome(browser, server):
    yield browser
    browser.send("Page.navigate", {"url": "about:blank"})
    browser.wait("location.href === 'about:blank'")
    browser.send("Storage.clearDataForOrigin", {"origin": server, "storageTypes": "all"})
    browser.touch(False)
    browser.size(1920, 1080)
