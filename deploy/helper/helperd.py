import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8002
SETTINGS_URL = "http://127.0.0.1:8000/api/settings"
SOLOIST_EXPIRES = "/opt/soloist/expires"
SOLOIST_CTL = ["/opt/soloist/soloist", "ctl", "-D", "/var/lib/soloist"]
SOLOIST_NOW = [*SOLOIST_CTL, "now", "--json"]
SOLOIST_COMMANDS = ("play", "pause", "next", "prev", "volume", "shuffle", "repeat", "seek")
SOLOIST_WORDS = {"shuffle": ("on", "off"), "repeat": ("off", "context", "track")}
SOLOIST_CTL_TIMEOUT_S = 2
SOLOIST_RESTART = ["sudo", "-n", "systemctl", "restart", "homeboard-soloist"]
SOLOIST_RESTART_TIMEOUT_S = 15
REBOOT = ["sudo", "-n", "systemctl", "reboot"]
REBOOT_TIMEOUT_S = 15
DEFAULT_IDLE_MINUTES = 10
CONNECT_TRIES = 5
CONNECT_GAP_S = 3
CONNECT_BUDGET_S = 15
PLAYING_WAIT_S = 2
BLUETOOTHCTL_TIMEOUT_S = 20
WPCTL_TIMEOUT_S = 5
DEFAULT_VOLUME = 100
SINK_WAIT_S = 20
SINK_POLL_S = 1
TICK_S = 5
RECONCILE_S = 60
MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VOLUME_RE = re.compile(r"^Volume: (\d+(?:\.\d+)?)")


class IdleState:
    def __init__(self):
        self.playing = False
        self.deadline = None
        self.stopped_at = None

    def set_playing(self, playing, now, idle_minutes=DEFAULT_IDLE_MINUTES):
        self.playing = playing
        if playing:
            self.deadline = None
            self.stopped_at = None
            return "connect"
        self.stopped_at = now
        self.deadline = now + idle_minutes * 60
        return None

    def tick(self, now):
        if self.deadline is not None and now >= self.deadline:
            self.deadline = None
            return "disconnect"
        return None

    def idle_minutes(self, now):
        if self.playing or self.stopped_at is None:
            return 0
        return int((now - self.stopped_at) // 60)


def bluetoothctl(*args):
    try:
        out = subprocess.run(
            ["bluetoothctl", *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=BLUETOOTHCTL_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout


def run_out(cmd):
    try:
        out = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=WPCTL_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def speaker_sink(mac):
    if not mac:
        return None
    text = run_out(["pw-dump"])
    try:
        objects = json.loads(text) if text else []
    except ValueError:
        return None
    for o in objects if isinstance(objects, list) else []:
        props = ((o.get("info") or {}).get("props") or {}) if isinstance(o, dict) else {}
        if (
            props.get("media.class") == "Audio/Sink"
            and str(props.get("api.bluez5.address", "")).upper() == mac
        ):
            return o.get("id")
    return None


def get_volume(node):
    m = VOLUME_RE.match((run_out(["wpctl", "get-volume", str(node)]) or "").strip())
    return round(float(m.group(1)) * 100) if m else None


def set_volume(node, percent):
    run_out(["wpctl", "set-volume", str(node), f"{percent / 100:.2f}"])
    return get_volume(node)


def speaker_info(mac):
    if not mac:
        return {"mac": None, "connected": False, "name": None}
    text = bluetoothctl("info", mac)
    name = None
    for line in text.splitlines():
        key, _, value = line.strip().partition(": ")
        if key in ("Name", "Alias") and name is None:
            name = value
    return {"mac": mac, "connected": "Connected: yes" in text, "name": name}


def soloist_expires():
    try:
        with open(SOLOIST_EXPIRES, encoding="utf-8") as f:
            text = f.read().strip()
    except OSError:
        return None
    return text if DATE_RE.match(text) else None


def soloist_playing():
    text = run_out(SOLOIST_NOW)
    try:
        now = json.loads(text) if text else None
    except ValueError:
        return None
    if not isinstance(now, dict):
        return None
    status = now.get("status")
    if status == "playing":
        return now.get("is_active") is not False
    if status in ("paused", "idle"):
        return False
    return None


def soloist_run(args, timeout):
    try:
        return subprocess.run(
            args, check=False, capture_output=True, text=True, timeout=max(0.1, timeout)
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def soloist_active(deadline):
    done = soloist_run(SOLOIST_NOW, deadline - time.monotonic())
    try:
        now = json.loads(done.stdout) if done and done.returncode == 0 and done.stdout else None
    except ValueError:
        return False
    return isinstance(now, dict) and now.get("is_active") is True


def soloist_command(command, value=None):
    deadline = time.monotonic() + SOLOIST_CTL_TIMEOUT_S
    if not soloist_active(deadline):
        return 409, {"detail": "board is not the active device"}
    args = [command] if value is None else [command, str(value)]
    done = soloist_run([*SOLOIST_CTL, *args], deadline - time.monotonic())
    if done is None:
        return 504, {"detail": "soloist did not answer", "status": None}
    return (200 if done.returncode == 0 else 502), {"status": done.returncode}


def soloist_request(body):
    command = body.get("command")
    value = body.get("value")
    if command not in SOLOIST_COMMANDS:
        return 400, {"detail": "command not allowed"}
    if command == "volume":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
            return 400, {"detail": "volume must be an integer from 0 to 100"}
    elif command == "seek":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return 400, {"detail": "seek must be a whole number of ms from 0"}
    elif command in SOLOIST_WORDS:
        if value not in SOLOIST_WORDS[command]:
            return 400, {"detail": f"{command} takes one of {', '.join(SOLOIST_WORDS[command])}"}
    elif value is not None:
        return 400, {"detail": "this command takes no value"}
    return soloist_command(command, value)


def restart_soloist():
    try:
        done = subprocess.run(SOLOIST_RESTART, check=False, timeout=SOLOIST_RESTART_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def read_setting(key):
    try:
        with urllib.request.urlopen(SETTINGS_URL, timeout=5) as resp:
            return json.loads(resp.read())[key]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def idle_setting():
    v = read_setting("speaker_idle_minutes")
    return v if isinstance(v, int) and v > 0 else DEFAULT_IDLE_MINUTES


def volume_setting():
    v = read_setting("speaker_volume")
    ok = isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100
    return v if ok else DEFAULT_VOLUME


class Helper:
    def __init__(self, mac):
        self.mac = mac
        self.state = IdleState()
        self.lock = threading.Lock()
        self.bt_lock = threading.Lock()
        self.connect_ok = None
        self.connecting = None

    def connected(self):
        return speaker_info(self.mac)["connected"]

    def connect(self):
        deadline = time.monotonic() + CONNECT_BUDGET_S
        if not self.bt_lock.acquire(timeout=CONNECT_BUDGET_S):
            return False
        try:
            for attempt in range(CONNECT_TRIES):
                if time.monotonic() >= deadline:
                    break
                if self.connected():
                    return True
                if time.monotonic() >= deadline:
                    break
                bluetoothctl("connect", self.mac)
                if self.connected():
                    return True
                if attempt < CONNECT_TRIES - 1:
                    time.sleep(max(0, min(CONNECT_GAP_S, deadline - time.monotonic())))
            return False
        finally:
            self.bt_lock.release()

    def connect_async(self):
        with self.lock:
            job = self.connecting
            if job is None or not job.is_alive():
                job = threading.Thread(target=self.run_connect, daemon=True)
                self.connecting = job
                job.start()
        job.join(PLAYING_WAIT_S)
        return None if job.is_alive() else self.connect_ok

    def run_connect(self):
        self.connect_ok = self.connect()

    def disconnect(self):
        with self.bt_lock:
            bluetoothctl("disconnect", self.mac)
            return self.connected()

    def volume(self):
        node = speaker_sink(self.mac)
        return {"volume": None if node is None else get_volume(node)}

    def set_volume(self, percent=None):
        wait = percent is None
        if wait:
            percent = volume_setting()
        node = speaker_sink(self.mac)
        deadline = time.monotonic() + SINK_WAIT_S
        while node is None and wait and time.monotonic() < deadline:
            time.sleep(SINK_POLL_S)
            node = speaker_sink(self.mac)
        if node is None:
            return None
        return {"volume": set_volume(node, percent)}

    def status(self):
        with self.lock:
            playing = self.state.playing
            idle = self.state.idle_minutes(time.monotonic())
            job = self.connecting
        speaker = speaker_info(self.mac)
        return {
            "speaker": speaker,
            "playing": playing,
            "idle_minutes": idle,
            "soloist_expires": soloist_expires(),
            "connect_ok": self.connect_ok,
            "connecting": job is not None and job.is_alive(),
            "sink": speaker_sink(self.mac) if speaker["connected"] else None,
        }

    def set_playing(self, playing):
        minutes = DEFAULT_IDLE_MINUTES if playing else idle_setting()
        with self.lock:
            action = self.state.set_playing(playing, time.monotonic(), minutes)
        if action == "connect" and self.mac:
            return self.connect_async()
        return None

    def reconcile(self, startup=False):
        playing = soloist_playing()
        if playing is None:
            playing = False if startup else None
        with self.lock:
            changed = playing is not None and (startup or playing != self.state.playing)
        if changed:
            self.set_playing(playing)

    def tick(self):
        with self.lock:
            action = self.state.tick(time.monotonic())
        if action == "disconnect" and self.mac:
            self.disconnect()

    def run_timer(self):
        checked = time.monotonic()
        while True:
            time.sleep(TICK_S)
            if time.monotonic() - checked >= RECONCILE_S:
                checked = time.monotonic()
                self.reconcile()
            self.tick()


def make_handler(helper):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def read_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:
                return None
            return body if isinstance(body, dict) else None

        def do_GET(self):
            if self.path == "/status":
                return self.reply(200, helper.status())
            if self.path == "/volume":
                return self.reply(200, helper.volume())
            self.reply(404, {"detail": "not found"})

        def do_POST(self):
            body = self.read_body()
            if body is None:
                return self.reply(400, {"detail": "body must be a JSON object"})
            if self.path == "/reboot":
                done = soloist_run(REBOOT, REBOOT_TIMEOUT_S)
                ok = done is not None and done.returncode == 0
                return self.reply(200 if ok else 500, {"rebooting": ok})
            if self.path == "/soloist/restart":
                ok = restart_soloist()
                return self.reply(200 if ok else 500, {"restarted": ok})
            if self.path == "/soloist":
                return self.reply(*soloist_request(body))
            if self.path == "/playing":
                playing = body.get("playing")
                if not isinstance(playing, bool):
                    return self.reply(400, {"detail": "playing must be true or false"})
                ok = helper.set_playing(playing)
                code = 503 if ok is False else 202 if ok is None and playing and helper.mac else 200
                return self.reply(code, helper.status())
            if self.path not in ("/connect", "/disconnect", "/volume"):
                return self.reply(404, {"detail": "not found"})
            if not helper.mac:
                return self.reply(409, {"detail": "no speaker paired"})
            if self.path == "/volume":
                v = body.get("volume")
                bad = isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 100
                if v is not None and bad:
                    return self.reply(400, {"detail": "volume must be an integer from 0 to 100"})
                done = helper.set_volume(v)
                if done is None:
                    return self.reply(409, {"detail": "speaker not connected"})
                return self.reply(200, done)
            if self.path == "/connect":
                return self.reply(200, {"connected": helper.connect()})
            self.reply(200, {"connected": helper.disconnect()})

        def log_message(self, format, *args):
            pass

    return Handler


def main():
    mac = os.environ.get("SPEAKER_MAC", "").strip().upper()
    helper = Helper(mac if MAC_RE.match(mac) else "")
    helper.reconcile(startup=True)
    threading.Thread(target=helper.run_timer, daemon=True).start()
    ThreadingHTTPServer((HOST, PORT), make_handler(helper)).serve_forever()


if __name__ == "__main__":
    main()
