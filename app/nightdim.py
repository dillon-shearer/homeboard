import sqlite3
import threading
from datetime import datetime, timedelta

from app import db, events

CHECK_S = 30
STAMP = "%Y-%m-%dT%H:%M"


def last_boundary(now: datetime, start: str, end: str) -> tuple[datetime, str]:
    found = None
    for days in (0, 1):
        day = now.date() - timedelta(days=days)
        for hhmm, kind in ((start, "night"), (end, "day")):
            h, m = (int(x) for x in hhmm.split(":"))
            at = datetime(day.year, day.month, day.day, h, m)
            if at <= now and (found is None or at > found[0]):
                found = (at, kind)
    return found


def tick(conn: sqlite3.Connection, now: datetime) -> bool:
    s = db.get_settings(conn)
    if not s["night_dim"]:
        return False
    at, kind = last_boundary(now, s["night_start"], s["night_end"])
    stamp = at.strftime(STAMP)
    if s["night_dim_last"] is not None and stamp <= s["night_dim_last"]:
        return False
    level = s["night_brightness"] if kind == "night" else s["day_brightness"]
    db.update_settings(conn, brightness=level)
    db.set_night_dim_last(conn, stamp)
    events.publish("settings_changed")
    return True


def _loop(db_path, stop: threading.Event) -> None:
    while True:
        try:
            conn = db.connect(db_path)
            try:
                tick(conn, datetime.now())
            finally:
                conn.close()
        except sqlite3.Error:
            pass
        if stop.wait(CHECK_S):
            return


def start(db_path) -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=_loop, args=(db_path, stop), name="night-dim", daemon=True).start()
    return stop
