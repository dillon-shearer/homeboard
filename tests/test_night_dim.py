import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import db, events, nightdim
from app.main import create_app
from tests.test_tv_admin import SETTINGS_JS, _tv, needs_node

REAL_START = nightdim.start


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    db.migrate(c)
    yield c
    c.close()


def at(day, hhmm):
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(2026, 12, day, h, m)


def brightness(conn):
    return db.get_settings(conn)["brightness"]


def test_crossing_22_and_08(conn):
    nightdim.tick(conn, at(1, "21:00"))
    assert brightness(conn) == 100
    nightdim.tick(conn, at(1, "21:59"))
    events.last_event = None
    assert nightdim.tick(conn, at(1, "22:00"))
    assert brightness(conn) == 40
    assert events.last_event == "settings_changed"
    assert not nightdim.tick(conn, at(2, "07:59"))
    assert nightdim.tick(conn, at(2, "08:00"))
    assert brightness(conn) == 100


def test_manual_change_is_kept_until_next_boundary(conn):
    nightdim.tick(conn, at(1, "22:00"))
    db.update_settings(conn, brightness=70)
    nightdim.tick(conn, at(1, "23:30"))
    assert brightness(conn) == 70
    nightdim.tick(conn, at(2, "08:00"))
    assert brightness(conn) == 100


def test_start_after_missed_boundary(conn):
    with conn:
        conn.execute("UPDATE settings SET night_dim_last = '2026-11-30T08:00'")
    assert nightdim.tick(conn, at(1, "02:00"))
    assert brightness(conn) == 40


def test_phone_change_during_a_tick_is_not_overwritten(conn):
    seen = db.get_settings(conn)
    db.update_settings(conn, night_brightness=20)
    assert not db.apply_night_level(conn, seen, 40, "2026-12-01T22:00")
    assert brightness(conn) == 100
    assert nightdim.tick(conn, at(1, "22:00"))
    assert brightness(conn) == 20


def test_off_writes_nothing(conn):
    db.update_settings(conn, night_dim=False)
    assert not nightdim.tick(conn, at(1, "22:00"))
    s = db.get_settings(conn)
    assert s["brightness"] == 100 and s["night_dim_last"] is None


@pytest.mark.parametrize(
    "start,end,now,level",
    [
        ("22:00", "08:00", "23:00", 40),
        ("22:00", "08:00", "12:00", 100),
        ("08:00", "22:00", "23:00", 100),
        ("08:00", "22:00", "12:00", 40),
        ("08:00", "22:00", "02:00", 100),
    ],
)
def test_start_and_end_either_order(conn, start, end, now, level):
    db.update_settings(conn, night_start=start, night_end=end)
    nightdim.tick(conn, at(1, now))
    assert brightness(conn) == level


def test_put_night_start_reapplies(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        s = client.get("/api/settings").json()
        assert (s["night_dim"], s["night_start"], s["night_end"]) == (True, "22:00", "08:00")
        assert (s["night_brightness"], s["day_brightness"]) == (40, 100)
        assert client.put("/api/settings", json={"night_start": "08:00"}).status_code == 422
        conn = db.connect(tmp_path / "homeboard.db")
        try:
            nightdim.tick(conn, at(1, "23:00"))
            assert brightness(conn) == 40
            assert client.put("/api/settings", json={"night_start": "23:30"}).status_code == 200
            nightdim.tick(conn, at(1, "23:00"))
            assert brightness(conn) == 100
        finally:
            conn.close()


@needs_node
def test_phone_night_controls_put_only_their_field():
    r = _tv(
        """
        document.dispatchEvent = () => {};
        globalThis.CustomEvent = function () {};
        Object.assign(server.settings, { night_dim: false, night_start: "22:00",
          night_end: "08:00", night_brightness: 40, day_brightness: 100 });
        await settle();
        const offDisabled = all["night-start"].disabled && all["night-brightness-plus"].disabled;
        server.settings.night_dim = true;
        all["night-start"].disabled = false;
        all["night-start"].value = "08:00";
        all["night-start"].fire("change");
        const same = { error: !all["night-error"].hidden, value: all["night-start"].value };
        all["night-start"].value = "21:30";
        all["night-start"].fire("change");
        await settle();
        all["night-brightness"].value = "45";
        all["night-brightness"].fire("input");
        const label = all["night-brightness-value"].textContent;
        all["night-brightness"].fire("change");
        await settle();
        all["day-brightness"].value = "90";
        all["day-brightness"].fire("change");
        await settle();
        console.log(JSON.stringify({ offDisabled, same, label, calls }));
        """,
        SETTINGS_JS,
    )
    assert r["offDisabled"] is True
    assert r["same"] == {"error": True, "value": "22:00"}
    assert r["label"] == "45%"
    assert r["calls"] == [
        {"method": "PUT", "url": "/api/settings", "body": {"night_start": "21:30"}},
        {"method": "PUT", "url": "/api/settings", "body": {"night_brightness": 45}},
        {"method": "PUT", "url": "/api/settings", "body": {"day_brightness": 90}},
    ]


def test_app_start_runs_the_night_dim_thread(tmp_path, monkeypatch):
    monkeypatch.setattr(nightdim, "start", REAL_START)
    with TestClient(create_app(tmp_path)):
        conn = db.connect(tmp_path / "homeboard.db")
        try:
            deadline = time.monotonic() + 5
            while db.get_settings(conn)["night_dim_last"] is None:
                assert time.monotonic() < deadline
                time.sleep(0.02)
        finally:
            conn.close()


@needs_node
def test_phone_night_steppers_move_by_five():
    r = _tv(
        """
        document.dispatchEvent = () => {};
        globalThis.CustomEvent = function () {};
        Object.assign(server.settings, { night_dim: true, night_start: "22:00",
          night_end: "08:00", night_brightness: 40, day_brightness: 100 });
        await settle();
        all["night-brightness-plus"].fire("click");
        all["day-brightness-minus"].fire("click");
        const until = Date.now() + 5000;
        while (calls.length < 2 && Date.now() < until) await new Promise((r) => setTimeout(r, 20));
        console.log(JSON.stringify(calls.map((c) => c.body)));
        """,
        SETTINGS_JS,
    )
    assert r == [{"night_brightness": 45}, {"day_brightness": 95}]
